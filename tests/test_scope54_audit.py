import io
import json
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from unittest.mock import patch

if find_spec("langgraph") is not None:
    from aegis.workflow import TextStrategy
    from examples.audit_scope54 import _citation_observations, _divergence, _pairwise, audit_text_scope
    from examples.run_scope54 import SCOPE54, main


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class Scope54AuditTests(unittest.TestCase):
    def test_incomplete_scope_is_an_early_divergence_for_either_final_decision(self):
        differences = [{
            "inferred": None, "basis": "missing", "expected_candidate_present": False,
        }]
        for outcome in ("clarify", "abstain"):
            with self.subTest(outcome=outcome):
                observed = {"outcome": "clarify", "reason": "ambiguous_query"}
                problem = _divergence(False, {"outcome": outcome}, observed, differences, False, None)
                self.assertEqual(problem["stage"], "scope_resolution")
                self.assertEqual(problem["primary"], "scope_not_found")
        self.assertIsNone(_divergence(True, {"outcome": "clarify"}, observed, differences, False, None))

    def test_missing_packets_are_distinct_from_observed_empty_packets(self):
        label = {"citations": [[1, 2, 3]]}
        manifest = {"document_id": "doc", "snapshot_sha256": "sha"}
        run = {"evidence": []}
        self.assertEqual(_citation_observations(label, manifest, run, True), (None, []))
        run.update(hybrid={"citations": []}, scope_packet=None)
        self.assertEqual(_citation_observations(label, manifest, run, False), (None, []))
        self.assertEqual(_citation_observations(label, manifest, run, True), (False, []))
        run["hybrid"]["citations"].append({
            "address": {"page": 1, "line": 2, "column": 3}, "document_id": "doc", "snapshot_sha256": "sha",
        })
        self.assertEqual(_citation_observations(label, manifest, run, True), (True, ["hybrid"]))

    def test_pairwise_detects_different_hits_with_identical_totals(self):
        first, second, third = TextStrategy
        observation = {"outcome": "clarify", "reason": "ambiguous_query", "fact": None, "events": []}
        paired = {
            "a": {arm: {"run": observation, "correct": arm == first} for arm in (first, second, third)},
            "b": {arm: {"run": observation, "correct": arm != first} for arm in (first, second, third)},
        }
        difference = _pairwise(paired)[0]
        self.assertEqual(difference[f"correct_only_in_{first}"], ["a"])
        self.assertEqual(difference[f"correct_only_in_{second}"], ["b"])
        self.assertEqual(difference["outcome"], [])

    def test_audit_serialization_preserves_each_case_and_verdict(self):
        corpus = SCOPE54 / "manifest.json"
        gold = json.loads((SCOPE54 / "gold.json").read_bytes())
        summaries = []
        audits = []
        for flags in ([], ["--audit"]):
            stream = io.StringIO()
            with patch("sys.argv", ["run_scope54", "--encoder", "fixture", *flags]), redirect_stdout(stream):
                main()
            records = [json.loads(line) for line in stream.getvalue().splitlines()]
            summary, rows = audit_text_scope(records, corpus, gold)
            summaries.append(summary)
            audits.append(rows)
        self.assertEqual(summaries[0]["cases"], 107)
        scored = [[(row["case_id"], row["strategy"], row["correct"], row["run"]["outcome"]) for row in rows]
                  for rows in audits]
        self.assertEqual(scored[0], scored[1])
        self.assertEqual(summaries[0]["pairwise"], summaries[1]["pairwise"])
        self.assertEqual(len(audits[1]), 321)
        self.assertEqual(len({(row["case_id"], row["strategy"]) for row in audits[1]}), 321)
        for row in audits[1]:
            self.assertIn("hybrid", row["run"])
            self.assertIn("scope_packet", row["run"])
            if not row["retrieval_reached"]:
                self.assertIsNone(row["expected_citation_retrieved"])
