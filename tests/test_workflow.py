import unittest
from dataclasses import replace
from decimal import Decimal
from importlib.util import find_spec

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceReason, LookupScope, QuerySpec, SourceCell, ValueKind
from aegis.navigation import AgentLimits, AgentStop, DenseSearch, Finish, Grep, PlannerReply, ReadRange
from aegis.retrieval import RetrievalIndex, SearchConfig
from aegis.routing import Resources, Route, RoutingPolicy


HAS_GRAPH = find_spec("langgraph") is not None
if HAS_GRAPH:
    from aegis.workflow import Outcome, Request, SystemMode, Workflow
    from examples.run_workflow import FixtureEncoder


SCOPE = LookupScope("county", "revenue", "2024-25", "statement-3", "pounds", ValueKind.TOTAL)
SPEC = QuerySpec(SCOPE)
SUBTOTAL = SourceCell(CellAddress(1, 1, 1), "9.10", replace(SCOPE, value_kind=ValueKind.SUBTOTAL))
TOTAL = SourceCell(CellAddress(1, 2, 1), "10.11", SCOPE)
CONFLICT = SourceCell(CellAddress(1, 3, 1), "11.12", SCOPE)
POLICY = RoutingPolicy(Resources(4000, 100, 100), Resources(1000, 50, 50))
BUDGET = Resources(7000, 150, 150)
RESCUE_QUERY = "county statement-3 revenue subtotal 2024-25 pounds"


class Script:
    def __init__(self, *actions):
        self.actions = iter(actions)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return PlannerReply(next(self.actions), tokens=0, usd_micros=0)


@unittest.skipUnless(HAS_GRAPH, "install the graph extra")
class WorkflowTests(unittest.TestCase):
    def workflow(self, planner=None, cells=(SUBTOTAL, TOTAL), **kwargs):
        index = RetrievalIndex(
            DocumentSnapshot("report", cells), FixtureEncoder(),
            config=SearchConfig(seed_k=1),
        )
        return Workflow(index, POLICY, planner=planner, **kwargs)

    def test_first_pass_uses_no_planner_and_ambiguity_skips_retrieval(self):
        planner = Script()
        workflow = self.workflow(planner)
        answer = workflow.run(Request(
            "county statement-3 total revenue 2024-25 pounds", SPEC, SystemMode.AEGIS, BUDGET,
        ))
        ambiguous = replace(SPEC, scope=replace(SCOPE, section=None))
        clarification = workflow.run(Request("total revenue", ambiguous, SystemMode.READ, BUDGET))
        self.assertEqual(answer.answer.plan.value, Decimal("10.11"))
        self.assertIsNone(answer.agent)
        self.assertIsNone(answer.final_verification)
        self.assertEqual(clarification.answer.outcome, Outcome.CLARIFY)
        self.assertEqual([event.stage for event in clarification.events], ["verify", "finish"])
        self.assertEqual(planner.requests, [])

    def test_aegis_rescues_subtotal_while_hybrid_abstains(self):
        planner = Script(Grep("revenue"), ReadRange(1, 2, 2), Finish((TOTAL.address,)))
        workflow = self.workflow(planner)
        hybrid = workflow.run(Request(RESCUE_QUERY, SPEC, SystemMode.HYBRID, BUDGET))
        adaptive = workflow.run(Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET))
        self.assertEqual(hybrid.answer.outcome, Outcome.ABSTAIN)
        self.assertIsNone(hybrid.agent)
        self.assertEqual(adaptive.hybrid.citations[0].address, SUBTOTAL.address)
        self.assertEqual(adaptive.initial_verification.decision.route, Route.READ)
        self.assertEqual(planner.requests[0].unresolved, ("wrong_value_kind",))
        self.assertEqual(adaptive.answer.plan.value, Decimal("10.11"))
        self.assertEqual([s.address for s in adaptive.answer.plan.citations], [TOTAL.address])
        self.assertEqual({s.address for s in adaptive.evidence}, {TOTAL.address, SUBTOTAL.address})
        self.assertEqual([e.stage for e in adaptive.events].count("read"), 1)

    def test_observed_conflict_survives_a_selective_finish(self):
        planner = Script(ReadRange(1, 2, 3), Finish((TOTAL.address,)))
        run = self.workflow(planner, (SUBTOTAL, TOTAL, CONFLICT)).run(
            Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET),
        )
        self.assertEqual(run.answer.outcome, Outcome.ABSTAIN)
        self.assertIsNone(run.answer.plan)
        self.assertEqual(run.final_verification.gate.reasons, (EvidenceReason.CONFLICTING_EVIDENCE,))
        self.assertEqual({s.address for s in run.evidence}, {SUBTOTAL.address, TOTAL.address, CONFLICT.address})

    def test_a_grep_location_cannot_be_cited_without_reading_the_cell(self):
        planner = Script(Grep("revenue"), Finish((TOTAL.address,)))
        run = self.workflow(planner).run(Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET))
        self.assertIn(TOTAL.address, {hit.address for hit in run.agent.history[0].result.locations})
        self.assertEqual(run.agent.stop, AgentStop.UNOBSERVED_CITATION)
        self.assertEqual(run.answer.outcome, Outcome.ABSTAIN)
        self.assertEqual([s.address for s in run.evidence], [SUBTOTAL.address])

    def test_tool_error_ends_the_run_without_retry(self):
        planner = Script(ReadRange(1, 2, 1))
        run = self.workflow(planner).run(Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET))
        self.assertEqual(run.answer.outcome, Outcome.ERROR)
        self.assertEqual(run.agent.stop, AgentStop.TOOL_ERROR)
        self.assertEqual(len(planner.requests), 1)
        self.assertIsNone(run.answer.plan)

    def test_budget_is_checked_before_escalation_and_before_tools(self):
        no_calls = Script()
        low_budget = replace(BUDGET, tokens=BUDGET.tokens - 1)
        stopped = self.workflow(no_calls).run(Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, low_budget))
        self.assertEqual(stopped.answer.reason, "read_budget_unavailable")
        self.assertEqual(no_calls.requests, [])

        def exceeds_allocation(request):
            return PlannerReply(ReadRange(1, 2, 2), tokens=request.remaining.tokens + 1, usd_micros=0)

        run = self.workflow(exceeds_allocation).run(Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET))
        self.assertEqual(run.agent.stop, AgentStop.RESOURCE_LIMIT)
        self.assertEqual(run.agent.tool_calls, 0)
        self.assertEqual(run.agent.known_tokens, 101)

    def test_time_and_tool_limits_stop_navigation(self):
        ticks = 0

        def slow_planner(request):
            nonlocal ticks
            ticks += request.remaining.milliseconds * 1_000_000
            return PlannerReply(ReadRange(1, 2, 2), tokens=0, usd_micros=0)

        expired = self.workflow(slow_planner, clock=lambda: ticks).run(
            Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET),
        )
        self.assertEqual(expired.agent.stop, AgentStop.DEADLINE)
        self.assertEqual(expired.agent.tool_calls, 0)
        planner = Script(Grep("revenue"), ReadRange(1, 2, 2))
        limited = self.workflow(planner, limits=AgentLimits(tools=1)).run(
            Request(RESCUE_QUERY, SPEC, SystemMode.AEGIS, BUDGET),
        )
        self.assertEqual(limited.agent.stop, AgentStop.TOOL_LIMIT)
        self.assertEqual(limited.agent.tool_calls, 1)
        self.assertIsNone(limited.answer.plan)

    def test_missing_usage_disables_the_action_and_preserves_known_cost(self):
        def missing_usage(_):
            return PlannerReply(ReadRange(1, 2, 2), tokens=None, usd_micros=12)

        run = self.workflow(missing_usage).run(Request(RESCUE_QUERY, SPEC, SystemMode.READ, BUDGET))
        self.assertEqual(run.agent.stop, AgentStop.UNKNOWN_USAGE)
        self.assertFalse(run.agent.usage_complete)
        self.assertEqual(run.agent.known_usd_micros, 12)
        self.assertEqual(run.agent.tool_calls, 0)
        self.assertEqual(run.answer.outcome, Outcome.ERROR)

    def test_agentic_mode_has_only_the_dense_tool(self):
        planner = Script(DenseSearch("county statement-3 revenue total 2024-25"), Finish((TOTAL.address,)))
        run = self.workflow(planner).run(Request(RESCUE_QUERY, SPEC, SystemMode.AGENTIC_RAG, BUDGET))
        self.assertEqual(planner.requests[0].tools, ("dense_search",))
        self.assertEqual(run.answer.plan.value, Decimal("10.11"))
        self.assertIsNone(run.hybrid)
        self.assertIsNone(run.final_verification)
        wrong_tool = Script(Grep("revenue"))
        blocked = self.workflow(wrong_tool).run(Request(RESCUE_QUERY, SPEC, SystemMode.AGENTIC_RAG, BUDGET))
        self.assertEqual(blocked.agent.stop, AgentStop.INVALID_TOOL)
        self.assertEqual(blocked.agent.tool_calls, 0)

    def test_standalone_read_without_evidence_does_not_report_a_new_read_budget_failure(self):
        def abandon(_):
            return PlannerReply(Finish(()), tokens=30, usd_micros=12)

        run = self.workflow(abandon).run(Request(RESCUE_QUERY, SPEC, SystemMode.READ, BUDGET))
        self.assertEqual(run.answer.outcome, Outcome.ABSTAIN)
        self.assertEqual(run.answer.reason, "navigation_exhausted")
        self.assertIsNone(run.final_verification)
