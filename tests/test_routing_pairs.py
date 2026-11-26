import io
import json
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from unittest.mock import patch

from aegis.evidence import QuerySpec
from aegis.retrieval import RetrievalIndex, SearchConfig
from aegis.routing import Resources, Route
from examples.evaluate_routing_pairs import evaluate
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
