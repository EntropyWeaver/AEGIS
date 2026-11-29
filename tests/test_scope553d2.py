import hashlib
import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from aegis.evidence import CellAddress, DocumentSnapshot, QuerySpec, SourceCell
from aegis.scope_resolution import FieldResolution, ResolutionBasis, ScopeResolution

if find_spec("langgraph") is not None:
    from examples.evaluate_scope553d2 import _check_same_proposal
    from examples.run_lookup import parse_scope
    from examples.run_scope553d1 import repair_concept
    from examples.run_scope553d2 import check_intent


CONTROLS = Path(__file__).resolve().parents[1] / "examples" / "fixtures" / "scope553d2" / "controls.json"


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ConceptIntentTests(unittest.TestCase):
    def test_frozen_controls(self):
        raw = CONTROLS.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), "72e12a01febe355ec197bcca9ac58cbb032139a921c3bd6793047114776af3ce")
        for document in json.loads(raw)["documents"]:
            scope = document["scope"]
            cells = tuple(SourceCell(
                CellAddress(1, index, 1), record["text"],
                parse_scope(scope | {key: value for key, value in record.items() if key != "text"}),
            ) for index, record in enumerate(document["cells"], 1))
            snapshot = DocumentSnapshot(document["id"], cells)
            for case in document["cases"]:
                with self.subTest(document=document["id"], case=case["id"]):
                    query = parse_scope(scope | case.get("scope", {}))
                    resolution = ScopeResolution(QuerySpec(query), (FieldResolution("concept", ResolutionBasis.MISSING),))
                    packet = tuple(snapshot.cite(cells[index - 1].address) for index in case["packet"])
                    d1 = repair_concept(case["question"], resolution, snapshot, packet)
                    result = repair_concept(case["question"], resolution, snapshot, packet, intent_guard=check_intent)
                    self.assertEqual(result.candidates, d1.candidates)
                    self.assertEqual(result.proposal, d1.proposal)
                    if case["expected"] == "answer":
                        self.assertEqual(result.gate, d1.gate)
                        self.assertEqual(str(result.gate.plan.value), case["value"])
                    else:
                        outcome = result.intent.outcome if result.intent is not None else "clarify"
                        self.assertEqual(outcome, case["expected"])
                        self.assertIsNone(result.gate)

    def test_veto_happens_before_numeric_verification(self):
        data = json.loads(CONTROLS.read_bytes())["documents"][0]
        scope = parse_scope(data["scope"])
        cell = SourceCell(CellAddress(1, 1, 1), "4", parse_scope(data["scope"] | {"concept": "alpha particle mass"}))
        snapshot = DocumentSnapshot(data["id"], (cell,))
        resolution = ScopeResolution(QuerySpec(scope), (FieldResolution("concept", ResolutionBasis.MISSING),))
        with patch("examples.run_scope553d1.verify_lookup") as verifier:
            result = repair_concept(
                "What is the particle mass in kg?", resolution, snapshot, (snapshot.cite(cell.address),),
                intent_guard=check_intent,
            )
        self.assertEqual(result.reason, "intent_rejected")
        verifier.assert_not_called()

    def test_generic_label_cannot_cover_a_more_specific_request(self):
        data = json.loads(CONTROLS.read_bytes())["documents"][0]
        scope = parse_scope(data["scope"])
        cell = SourceCell(CellAddress(1, 1, 1), "4", parse_scope(data["scope"] | {"concept": "particle mass"}))
        snapshot = DocumentSnapshot(data["id"], (cell,))
        resolution = ScopeResolution(QuerySpec(scope), (FieldResolution("concept", ResolutionBasis.MISSING),))
        for qualifier, outcome in (("dark matter", "abstain"), ("inertial", "clarify")):
            with self.subTest(qualifier=qualifier):
                result = repair_concept(
                    f"What is the {qualifier} particle mass in kg?",
                    resolution, snapshot, (snapshot.cite(cell.address),), intent_guard=check_intent,
                )
                self.assertEqual(result.intent.outcome, outcome)
                self.assertEqual(result.intent.requested_concept, f"{qualifier} particle mass")
                self.assertIsNone(result.gate)

    def test_audit_rejects_changed_proposal_or_verified_fact(self):
        original = {"proposal": "alpha particle mass", "candidates": [], "gate": {"status": "pass"}, "fact": {"value": "4"}}
        previous = {"repair": original}
        accepted = original | {"intent": {"outcome": "supported"}}
        for changed in ({"proposal": "beta particle mass"}, {"fact": {"value": "2"}}, {"candidates": ["changed"]}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                _check_same_proposal(previous, {"id": "alpha", "repair": accepted | changed})
