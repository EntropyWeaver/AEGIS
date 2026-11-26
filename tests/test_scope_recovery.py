import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, QuerySpec, SourceCell, ValueKind
from aegis.navigation import AgentLimits
from aegis.retrieval import RetrievalIndex, ScopeCatalog, ScopePacketStatus, SearchConfig
from aegis.routing import Resources
from examples.run_lookup import DEMO_POLICY


HAS_GRAPH = find_spec("langgraph") is not None
if HAS_GRAPH:
    from aegis.workflow import Request, SystemMode, Workflow
    from examples.evaluate_scope53 import evaluate_scope
    from examples.run_scope53 import SCOPE53, main
    from examples.run_workflow import WORKFLOW_BUDGET, FixtureEncoder, fixture_planner


@unittest.skipUnless(HAS_GRAPH, "install the graph extra")
class ScopeRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.scope = LookupScope("plant", "rotor length", "2026", "section a", "mm", ValueKind.VALUE)
        self.target = SourceCell(CellAddress(1, 1, 1), "100", self.scope)
        self.request = Request("rotor length", QuerySpec(self.scope), SystemMode.AEGIS, WORKFLOW_BUDGET)

    def workflow(self, *cells, complete=True, limits=AgentLimits(), packet_tokens=768):
        snapshot = DocumentSnapshot("test", cells)
        config = SearchConfig(seed_k=1, packet_tokens=packet_tokens)
        index = RetrievalIndex(snapshot, FixtureEncoder(), config=config)
        return Workflow(
            index, DEMO_POLICY, planner=fixture_planner, limits=limits,
            scope_catalog=ScopeCatalog(snapshot, complete=complete),
        )

    def test_complete_catalog_audits_a_hybrid_pass_for_hidden_conflict(self):
        conflict = SourceCell(CellAddress(1, 2, 1), "125", self.scope)
        workflow = self.workflow(self.target, conflict)
        with patch.object(workflow.index, "search", wraps=workflow.index.search) as search:
            result = workflow.compare_scope(self.request)
        self.assertEqual(search.call_count, 1)
        self.assertEqual(result.narrow_read.answer.outcome, "answer")
        self.assertIs(result.scope_read.hybrid, result.narrow.hybrid)
        self.assertEqual(result.scope_read.scope_packet.candidates, 2)
        self.assertEqual(result.scope_read.answer.reason, "conflicting_evidence")
        self.assertEqual(result.scope_only.answer, result.scope_read.answer)
        self.assertIsNone(result.scope_read.agent)

    def test_unresolved_compatible_cell_is_neither_support_nor_absence(self):
        unknown = SourceCell(CellAddress(1, 2, 1), "125", replace(self.scope, period=None))
        irrelevant = SourceCell(CellAddress(1, 3, 1), "70", replace(self.scope, section="other", period=None))
        workflow = self.workflow(self.target, unknown, irrelevant)
        result = workflow.compare_scope(self.request)
        packet = result.scope_read.scope_packet
        self.assertEqual(packet.status, ScopePacketStatus.PACKED)
        self.assertEqual([span.address for span in packet.citations], [self.target.address, unknown.address])
        self.assertEqual(result.scope_read.answer.outcome, "abstain")
        self.assertIn("structure_unknown", result.scope_read.initial_verification.gate.reasons)
        self.assertGreater(result.scope_read.agent.model_calls, 0)

    def test_certified_empty_result_skips_read_and_unverified_one_keeps_it(self):
        request = replace(self.request, spec=QuerySpec(replace(self.scope, concept="axle width")))
        complete = self.workflow(self.target).compare_scope(request).scope_read
        partial = self.workflow(self.target, complete=False).compare_scope(request).scope_read
        self.assertEqual(complete.answer.reason, "absent_from_snapshot")
        self.assertIsNone(complete.agent)
        self.assertEqual(partial.scope_packet.status, ScopePacketStatus.EMPTY)
        self.assertNotEqual(partial.answer.reason, "absent_from_snapshot")
        self.assertGreater(partial.agent.model_calls, 0)

    def test_packet_overflow_does_not_verify_a_subset(self):
        conflict = SourceCell(CellAddress(1, 2, 1), "125", self.scope)
        for config in ({"limits": AgentLimits(cells=1)}, {"packet_tokens": 20}):
            with self.subTest(config=config):
                scoped = self.workflow(self.target, conflict, **config).compare_scope(self.request).scope_read
                self.assertEqual(scoped.answer.reason, "scope_packet_limit")
                self.assertFalse(scoped.evidence)
                self.assertIsNone(scoped.agent)

    def test_no_scoped_recovery_with_unresolved_field_or_exhausted_budget(self):
        workflow = self.workflow(self.target)
        missing = replace(self.request, spec=QuerySpec(replace(self.scope, section=None)))
        depleted = replace(self.request, budget=Resources(1000, 3000, 3000))
        with patch.object(workflow.index, "pack_scope", wraps=workflow.index.pack_scope) as pack:
            self.assertEqual(workflow.compare_scope(missing).scope_read.answer.outcome, "clarify")
            self.assertEqual(workflow.compare_scope(depleted).scope_only.answer.reason, "budget_exhausted")
        pack.assert_not_called()

    def test_runner_keeps_gold_separate_and_evaluator_checks_fingerprints(self):
        stream = io.StringIO()
        manifest = SCOPE53 / "manifest.json"
        gold_path = SCOPE53 / "gold.json"
        with (
            patch("sys.argv", ["run_scope53", "--encoder", "fixture"]),
            patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as reads,
            redirect_stdout(stream),
        ):
            main()
        self.assertNotIn(gold_path, [call.args[0] for call in reads.call_args_list])
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        gold = json.loads(gold_path.read_bytes())
        report = evaluate_scope(rows, manifest, gold)
        self.assertEqual(report["by_arm"]["scope_read"]["correct"]["numerator"], 17)
        self.assertEqual(len(report["scope_diagnostics"]["confirmed_absences"]), 3)
        self.assertFalse(report["scope_diagnostics"]["false_absences"])
        rows[1]["scope_complete"] = False
        with self.assertRaisesRegex(ValueError, "Unexpected inputs"):
            evaluate_scope(rows, manifest, gold)
