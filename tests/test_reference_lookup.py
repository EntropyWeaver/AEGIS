"""Checks for citation of both endpoints of a registered reference."""

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from importlib.util import find_spec

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceReason, LookupScope, QuerySpec
from aegis.evidence import ReferenceEdge, SourceCell, ValueKind, verify_lookup
from aegis.lookup import evaluate_lookup
from aegis.navigation import Finish, PlannerReply, ReadRange
from aegis.retrieval import RetrievalIndex, ScopeCatalog, SearchConfig
from aegis.routing import Resources, Route, RoutingPolicy
from aegis.scope_resolution import ScopeResolver
from examples.run_lookup import FIXTURES, load_snapshot, parse_scope
from examples.run_read_bank import frozen_bank, make_snapshot

SCOPE = LookupScope("report", "mass", "2024", "inventory", "kg", ValueKind.VALUE)
TARGET = SourceCell(CellAddress(1, 1, 1), "12", SCOPE)
OTHER = SourceCell(CellAddress(2, 1, 1), "12", replace(SCOPE, section="annex"))
SOURCE = SourceCell(CellAddress(3, 1, 1), "See the inventory.", replace(SCOPE, concept="cross reference"))
EDGE = ReferenceEdge(SOURCE.address, TARGET.address)
SPEC = QuerySpec(SCOPE, reference=SOURCE.address)
POLICY = RoutingPolicy(Resources(2000, 100, 100), Resources(500, 10, 10))
BUDGET = Resources(4000, 200, 200)


class ReferenceVerificationTests(unittest.TestCase):
    def test_requires_observed_source_and_linked_target(self):
        snapshot = DocumentSnapshot("report", (SOURCE, TARGET, OTHER), (EDGE,))
        source, target, other = (snapshot.cite(cell.address) for cell in (SOURCE, TARGET, OTHER))
        result = verify_lookup(SPEC, snapshot, (target, other, source))
        self.assertEqual(result.plan.citations, (source, target))
        for spans, reason in (
            ((target,), EvidenceReason.REFERENCE_NOT_OBSERVED),
            ((source, other), EvidenceReason.REFERENCE_TARGET_NOT_OBSERVED),
        ):
            with self.subTest(reason=reason):
                result = evaluate_lookup(SPEC, snapshot, spans, BUDGET, POLICY)
                self.assertEqual(result.gate.reasons, (reason,))
                self.assertEqual(result.decision.route, Route.READ)
                self.assertIsNone(result.gate.plan)

    def test_same_number_at_wrong_destination_does_not_verify(self):
        changed = ReferenceEdge(SOURCE.address, OTHER.address)
        snapshot = DocumentSnapshot("report", (SOURCE, TARGET, OTHER), (changed,))
        spans = tuple(snapshot.cite(cell.address) for cell in snapshot.cells)
        result = verify_lookup(SPEC, snapshot, spans)
        self.assertIsNone(result.plan)
        self.assertEqual(result.reasons, (EvidenceReason.REFERENCE_TARGET_MISMATCH,))

    def test_link_edits_invalidate_old_citations_and_absence_blocks_generation(self):
        snapshot = DocumentSnapshot("report", (SOURCE, TARGET, OTHER), (EDGE,))
        without_edge = DocumentSnapshot("report", snapshot.cells)
        self.assertNotEqual(snapshot.sha256, without_edge.sha256)
        stale = verify_lookup(SPEC, without_edge, (snapshot.cite(SOURCE.address),))
        self.assertEqual(stale.reasons, (EvidenceReason.INVALID_PROVENANCE,))
        valid_number = without_edge.cite(TARGET.address)
        result = evaluate_lookup(SPEC, without_edge, (valid_number,), BUDGET, POLICY)
        self.assertIsNone(result.gate.plan)
        self.assertEqual(result.gate.reasons, (EvidenceReason.REFERENCE_UNRESOLVED,))
        self.assertEqual(result.decision.route, Route.ABSTAIN)
        self.assertEqual(verify_lookup(QuerySpec(SCOPE), without_edge, (valid_number,)).plan.citations,
                         (valid_number,))
        with self.assertRaises(ValueError):
            DocumentSnapshot("report", (SOURCE, OTHER), (EDGE,))

    def test_keeps_vetoes_from_observed_cells_outside_the_link(self):
        third = CellAddress(1, 2, 1)
        for rival, reason in (
            (SourceCell(third, "15", SCOPE), EvidenceReason.CONFLICTING_EVIDENCE),
            (SourceCell(third, "15", replace(SCOPE, section=None)), EvidenceReason.STRUCTURE_UNKNOWN),
        ):
            with self.subTest(reason=reason):
                snapshot = DocumentSnapshot("report", (SOURCE, TARGET, rival), (EDGE,))
                result = verify_lookup(SPEC, snapshot, [snapshot.cite(cell.address) for cell in snapshot.cells])
                self.assertIsNone(result.plan)
                self.assertIn(reason, result.reasons)

    def test_real_reference_bank(self):
        bank = FIXTURES / "real-crossref"
        origin = CellAddress(1, 1, 1)
        for subset in ("natural", "stress"):
            freeze, _, data = frozen_bank(subset, bank)
            gold_path = bank / f"{subset}-gold.json"
            self.assertEqual(sha256(gold_path.read_bytes()).hexdigest(), freeze["sha256"][gold_path.name])
            gold = json.loads(gold_path.read_bytes())
            for document in data["documents"]:
                snapshot = make_snapshot(document)
                if subset == "natural":
                    edges = tuple(ReferenceEdge(origin, cell.address) for cell in snapshot.cells
                                  if cell.address != origin)
                    snapshot = DocumentSnapshot(snapshot.document_id, snapshot.cells, edges)
                resolver = ScopeResolver(snapshot)
                spans = tuple(snapshot.cite(cell.address) for cell in snapshot.cells)
                for case in document["cases"]:
                    with self.subTest(family=document["family"], case=case["id"]):
                        spec = replace(resolver.resolve(case["text"]).spec, reference=origin)
                        expected = gold[document["family"]][case["id"]]
                        self.assertEqual(spec.scope, parse_scope(expected["scope"]))
                        result = verify_lookup(spec, snapshot, spans)
                        if subset == "natural":
                            self.assertEqual(str(result.plan.value), expected["value"])
                            self.assertEqual(
                                [span.address for span in result.plan.citations],
                                [CellAddress(*expected["link_citation"]), CellAddress(*expected["target_citation"])],
                            )
                        else:
                            self.assertEqual(result.reasons, (EvidenceReason.REFERENCE_UNRESOLVED,))
                            self.assertIsNone(result.plan)


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ReferenceWorkflowTests(unittest.TestCase):
    def test_catalog_route_packs_reference_and_target_with_text_scope(self):
        from aegis.workflow import Outcome, TextStrategy, Workflow

        snapshot = DocumentSnapshot("report", (SOURCE, TARGET, OTHER), (EDGE,))
        flow = Workflow(RetrievalIndex(snapshot), POLICY, scope_catalog=ScopeCatalog(snapshot))
        result = flow.run_text(
            "What is the mass in inventory?", BUDGET, ScopeResolver(snapshot),
            strategy=TextStrategy.SCOPE_ONLY, reference=SOURCE.address,
        )
        self.assertEqual(result.run.answer.outcome, Outcome.ANSWER)
        self.assertEqual([span.address for span in result.run.answer.plan.citations],
                         [SOURCE.address, TARGET.address])

    def test_read_can_supply_a_missing_source_citation(self):
        from aegis.workflow import Outcome, Request, SystemMode, Workflow
        from examples.run_workflow import FixtureEncoder

        snapshot = DocumentSnapshot("report", (SOURCE, TARGET), (EDGE,))
        actions = iter((ReadRange(3, 1, 1), Finish((SOURCE.address,))))

        def planner(request):
            self.assertEqual(request.spec.reference, SOURCE.address)
            self.assertEqual(request.unresolved, (EvidenceReason.REFERENCE_NOT_OBSERVED,))
            return PlannerReply(next(actions), tokens=0, usd_micros=0)

        index = RetrievalIndex(snapshot, FixtureEncoder(), config=SearchConfig(seed_k=1))
        flow = Workflow(index, POLICY, planner=planner)
        result = flow.run(Request("report mass inventory", SPEC, SystemMode.AEGIS, BUDGET))
        self.assertEqual(result.answer.outcome, Outcome.ANSWER)
        self.assertEqual([span.address for span in result.answer.plan.citations],
                         [SOURCE.address, TARGET.address])
