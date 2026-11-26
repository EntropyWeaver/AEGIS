import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from importlib.util import find_spec
from unittest.mock import patch

from aegis.evidence import CellAddress, DocumentSnapshot, QuerySpec, SourceCell
from aegis.navigation import Finish, Grep, PlannerReply, ReadRange
from aegis.retrieval import RetrievalIndex, SearchConfig
from aegis.routing import Resources, Route
from examples.evaluate_routing_pairs import evaluate, evaluate_expansion
from examples.run_lookup import DEMO_POLICY, FIXTURES, load_snapshot, parse_scope


HAS_GRAPH = find_spec("langgraph") is not None
if HAS_GRAPH:
    from aegis.workflow import Request, SystemMode, Workflow
    from examples.run_routing_pairs import main
    from examples.run_workflow import WORKFLOW_BUDGET, FixtureEncoder, fixture_planner


@unittest.skipUnless(HAS_GRAPH, "install the graph extra")
class RoutingPairsTests(unittest.TestCase):
    def setUp(self):
        snapshot = load_snapshot(FIXTURES / "routing_pairs_report.json")
        self.index = RetrievalIndex(snapshot, FixtureEncoder(), config=SearchConfig(seed_k=1))
        self.workflow = Workflow(self.index, DEMO_POLICY, planner=fixture_planner)
        queries = json.loads((FIXTURES / "routing_pairs_queries.json").read_bytes())
        rescue = next(case for case in queries["cases"] if case["id"] == "rescue")
        spec = QuerySpec(parse_scope(queries["query_defaults"] | rescue["scope"]))
        self.request = Request(rescue["text"], spec, SystemMode.AEGIS, WORKFLOW_BUDGET)

    def test_read_continuation_and_wider_packet_share_one_ranking(self):
        with patch.object(self.index, "search", wraps=self.index.search) as search:
            pair = self.workflow.compare(self.request)
        self.assertEqual(search.call_count, 1)
        self.assertIs(pair.with_read.hybrid, pair.hybrid.hybrid)
        self.assertIs(pair.with_read.initial_verification, pair.hybrid.initial_verification)
        self.assertIs(pair.expanded.hybrid.fused, pair.hybrid.hybrid.fused)
        self.assertEqual(pair.expanded.hybrid.seeds[:1], pair.hybrid.hybrid.seeds)
        self.assertEqual(len(pair.expanded.hybrid.seeds), 16)
        self.assertEqual(pair.hybrid.initial_verification.decision.route, Route.READ)
        self.assertIs(pair.adaptive, pair.with_read)
        self.assertEqual(str(pair.with_read.answer.plan.value), "101314.84")
        self.assertEqual(pair.expanded.answer.plan, pair.with_read.answer.plan)

    def test_missing_time_budget_leaves_read_unobserved(self):
        request = Request(self.request.question, self.request.spec, SystemMode.AEGIS, Resources(1000, 3000, 3000))
        pair = self.workflow.compare(request)
        self.assertIsNone(pair.with_read)
        self.assertEqual(pair.read_unobserved, "insufficient_diagnostic_budget")

    def test_expansion_diagnostic_observes_hidden_conflict_without_changing_pass(self):
        queries = json.loads((FIXTURES / "routing_pairs_queries.json").read_bytes())
        case = next(case for case in queries["cases"] if case["id"] == "hidden-conflict")
        spec = QuerySpec(parse_scope(queries["query_defaults"] | case["scope"]))
        request = replace(self.request, question=case["text"], spec=spec)
        with patch.object(self.index, "search", wraps=self.index.search) as search:
            result = self.workflow.compare_expansion(request, observe_read=True)
        self.assertEqual(search.call_count, 1)
        self.assertIs(result.narrow_read, result.narrow)
        self.assertIs(result.expand_read, result.narrow)
        self.assertEqual(result.expand_read.answer.outcome, "answer")
        self.assertEqual(result.observed_narrow_read.answer.reason, "conflicting_evidence")
        self.assertIs(result.observed_narrow_read.initial_verification, result.narrow.initial_verification)

    def test_cli_evaluates_observed_misses_and_preserves_conflicts(self):
        stream = io.StringIO()
        with patch("sys.argv", ["run_routing_pairs", "--comparators"]), redirect_stdout(stream):
            main()
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        gold = json.loads((FIXTURES / "routing_pairs_gold.json").read_bytes())
        report = evaluate(records, gold)
        routing = report["routing"]
        self.assertEqual(routing["rescued"], ["rescue"])
        self.assertEqual(routing["missed_due_to_budget"], ["budget-limited-rescue"])
        self.assertEqual(routing["expanded_hybrid_rescues"], ["rescue", "budget-limited-rescue"])
        self.assertEqual(routing["read_unobserved"], {"clarify": "clarification"})
        self.assertEqual(routing["missed_with_incorrect_answer"], ["hidden-conflict"])
        self.assertEqual(routing["routing_regret_quality"], {"numerator": 2, "denominator": 6, "rate": 2 / 6})
        conflict = next(case for case in report["cases"] if case["id"] == "conflict")
        self.assertEqual(conflict["reasons"]["with_read"], "conflicting_evidence")
        self.assertTrue(conflict["correct"]["adaptive"])

    def test_expansion_matrix_keeps_pass_fast_and_separates_budget_from_local_recovery(self):
        stream = io.StringIO()
        with patch("sys.argv", ["run_routing_pairs", "--expansion"]), redirect_stdout(stream):
            main()
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        gold = json.loads((FIXTURES / "routing_pairs_gold.json").read_bytes())
        report = evaluate_expansion(records, gold)
        arms = report["by_arm"]
        self.assertEqual([arms[name]["correct"]["numerator"] for name in (
            "narrow_read", "wide_fixed", "expand_local", "expand_read",
        )], [5, 7, 6, 6])
        self.assertEqual(report["expansion"]["fixed_wide_conflicts_after_narrow_pass"], ["hidden-conflict"])
        self.assertIn("budget-limited-rescue", report["expansion"]["local_corrections"])
        self.assertEqual(report["expansion"]["queries_with_read_avoided"], ["rescue", "conflict"])
        self.assertEqual(arms["wide_fixed"]["planner_calls"], 0)
        self.assertEqual(arms["expand_local"]["planner_calls"], 0)
        narrow_pass = next(row for row in records[1:] if row["id"] == "hidden-conflict")
        self.assertFalse(narrow_pass["expanded"])
        self.assertIsNone(narrow_pass["expand_read"]["navigation"])

    def test_read_can_rescue_a_citation_beyond_the_sixteenth_seed(self):
        scope = self.request.spec.scope
        target = SourceCell(CellAddress(2, 1, 1), "200", scope)
        distractors = tuple(
            SourceCell(CellAddress(1, line, 1), "180", replace(scope, period="2023-24"))
            for line in range(1, 18)
        )
        index = RetrievalIndex(
            DocumentSnapshot("larger-report", (*distractors, target)), FixtureEncoder(),
            config=SearchConfig(seed_k=8),
        )

        def planner(request):
            history = request.history
            if not history:
                action = Grep(request.spec.scope.period)
            elif len(history) == 1:
                address = history[0].result.locations[0].address
                action = ReadRange(address.page, address.line, address.line)
            else:
                action = Finish(tuple(span.address for span in history[-1].result.citations))
            return PlannerReply(action, tokens=0, usd_micros=0)

        workflow = Workflow(index, DEMO_POLICY, planner=planner)
        request = replace(self.request, question="river county total revenue 2023-24 in thousand pounds")
        with patch.object(index, "search", wraps=index.search) as search:
            result = workflow.compare_expansion(request)
        self.assertEqual(search.call_count, 1)
        self.assertIs(result.narrow.hybrid.fused, result.wide_fixed.hybrid.fused)
        self.assertEqual(len(result.wide_fixed.hybrid.seeds), 16)
        self.assertNotIn(target.address, result.wide_fixed.hybrid.seeds)
        self.assertTrue(result.expanded)
        self.assertEqual(result.expand_local.answer.outcome, "abstain")
        self.assertEqual(str(result.expand_read.answer.plan.value), "200")
        self.assertEqual(result.expand_read.agent.model_calls, 3)
        self.assertEqual(
            [event.stage for event in result.expand_read.events],
            ["hybrid", "verify", "hybrid_repack", "verify", "read", "reverify", "finish"],
        )
