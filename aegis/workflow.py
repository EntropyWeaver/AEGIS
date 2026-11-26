"""LangGraph orchestration for the hybrid, READ, agentic and adaptive systems."""

import operator
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from time import perf_counter_ns
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from aegis.evidence import EvidencePlan, EvidenceReason, EvidenceSpan, QuerySpec
from aegis.lookup import LookupResult, evaluate_lookup
from aegis.navigation import AgentLimits, AgentRun, AgentStop, Planner, run_agent
from aegis.retrieval import RetrievalIndex, SearchMode, SearchTrace
from aegis.routing import LookupStage, Resources, Route, RoutingPolicy


class SystemMode(StrEnum):
    HYBRID = "hybrid"
    READ = "read"
    AGENTIC_RAG = "agentic_rag"
    AEGIS = "aegis"


class Outcome(StrEnum):
    ANSWER = "answer"
    CLARIFY = "clarify"
    ABSTAIN = "abstain"
    ERROR = "error"


@dataclass(frozen=True)
class Request:
    question: str
    spec: QuerySpec
    mode: SystemMode
    budget: Resources


@dataclass(frozen=True)
class Event:
    stage: str
    elapsed_ms: float
    detail: str | None = None


@dataclass(frozen=True)
class Answer:
    outcome: Outcome
    reason: str
    plan: EvidencePlan | None = None


@dataclass(frozen=True)
class Run:
    answer: Answer
    initial_verification: LookupResult | None
    final_verification: LookupResult | None
    evidence: tuple[EvidenceSpan, ...]
    hybrid: SearchTrace | None
    agent: AgentRun | None
    events: tuple[Event, ...]
    elapsed_ms: float


@dataclass(frozen=True)
class _Context:
    index: RetrievalIndex
    planner: Planner | None
    policy: RoutingPolicy
    limits: AgentLimits
    clock: Callable[[], int]
    started_ns: int


class _State(TypedDict, total=False):
    request: Request
    hybrid: SearchTrace
    agent: AgentRun
    retrieval_error: str
    evidence: tuple[EvidenceSpan, ...]
    initial_verification: LookupResult
    final_verification: LookupResult
    answer: Answer
    events: Annotated[tuple[Event, ...], operator.add]


def _elapsed_ms(context: _Context, start: int) -> float:
    return (context.clock() - start) / 1_000_000


def _remaining(state: _State, context: _Context) -> Resources:
    budget = state["request"].budget
    agent = state.get("agent")
    deadline_ns = context.started_ns + budget.milliseconds * 1_000_000
    time_left_ns = max(0, deadline_ns - context.clock())
    return Resources(
        (time_left_ns + 999_999) // 1_000_000,
        max(0, budget.tokens - (agent.known_tokens if agent else 0)),
        max(0, budget.usd_micros - (agent.known_usd_micros if agent else 0)),
    )


def _entry(state: _State) -> Literal["verify", "retrieve_hybrid", "navigate"]:
    request = state["request"]
    if request.spec.scope.missing_fields():
        return "verify"
    if request.mode in (SystemMode.HYBRID, SystemMode.AEGIS):
        return "retrieve_hybrid"
    return "navigate"


def _retrieve_hybrid(state: _State, runtime: Runtime[_Context]) -> _State:
    context = runtime.context
    start = context.clock()
    request = state["request"]
    if _remaining(state, context).milliseconds == 0:
        return {"events": (Event("hybrid", 0, "deadline"),)}
    try:
        trace = context.index.search(
            request.question, SearchMode.HYBRID, entity=request.spec.scope.entity,
        )
    except Exception:
        return {
            "retrieval_error": "hybrid_error",
            "events": (Event("hybrid", _elapsed_ms(context, start), "error"),),
        }
    return {
        "hybrid": trace, "evidence": trace.citations,
        "events": (Event("hybrid", _elapsed_ms(context, start)),),
    }


def _navigate(state: _State, runtime: Runtime[_Context]) -> _State:
    context = runtime.context
    request = state["request"]
    stage = "read" if request.mode is not SystemMode.AGENTIC_RAG else "agentic_rag"
    start = context.clock()
    remaining = _remaining(state, context)
    reserve = context.policy.generate_and_validate
    verification_ms = context.limits.verification_ms
    cap = context.policy.read_and_reverify
    navigation_ms = min(cap.milliseconds, remaining.milliseconds - reserve.milliseconds) - verification_ms
    if navigation_ms <= 0 or not remaining.covers(reserve):
        return {
            "retrieval_error": "agent_budget_unavailable",
            "events": (Event(stage, _elapsed_ms(context, start), "budget_unavailable"),),
        }
    if context.planner is None:
        return {
            "retrieval_error": "planner_missing",
            "events": (Event(stage, _elapsed_ms(context, start), "planner_missing"),),
        }
    budget = Resources(
        navigation_ms,
        min(cap.tokens, remaining.tokens - reserve.tokens),
        min(cap.usd_micros, remaining.usd_micros - reserve.usd_micros),
    )
    prior = state.get("initial_verification")
    run = run_agent(
        request.question, request.spec, context.index, context.planner,
        dense=request.mode is SystemMode.AGENTIC_RAG,
        limits=context.limits, budget=budget, clock=context.clock,
        deadline_ns=context.started_ns + (
            request.budget.milliseconds - reserve.milliseconds - verification_ms
        ) * 1_000_000,
        unresolved=tuple(prior.gate.reasons) if prior else (),
    )
    existing = state.get("evidence", ())
    # Full citation identity matters. Two different cells with different values both reach the gate.
    citations = tuple(dict.fromkeys((*existing, *run.citations)))
    return {
        "agent": run, "evidence": citations,
        "events": (Event(stage, _elapsed_ms(context, start), run.stop),),
    }


def _verify(state: _State, runtime: Runtime[_Context]) -> _State:
    context = runtime.context
    request = state["request"]
    start = context.clock()
    after_read = "initial_verification" in state
    stage = LookupStage.INITIAL
    if after_read:
        stage = LookupStage.AFTER_READ
    elif "agent" in state:
        stage = LookupStage.AFTER_NAVIGATION
    result = evaluate_lookup(
        request.spec, context.index.snapshot, state.get("evidence", ()),
        _remaining(state, context), context.policy, stage=stage,
    )
    field = "final_verification" if after_read else "initial_verification"
    return {
        field: result,
        "events": (Event("reverify" if after_read else "verify", _elapsed_ms(context, start),
                         result.decision.route),),
    }


def _after_verify(state: _State) -> Literal["read_more", "finish"]:
    if (state["request"].mode is SystemMode.AEGIS and not state.get("retrieval_error")
            and state["initial_verification"].decision.route is Route.READ):
        return "read_more"
    return "finish"


def _finish(state: _State, runtime: Runtime[_Context]) -> _State:
    context = runtime.context
    start = context.clock()
    answer = _select_answer(state, context)
    return {"answer": answer, "events": (Event("finish", _elapsed_ms(context, start), answer.reason),)}


def _select_answer(state: _State, context: _Context) -> Answer:
    error = state.get("retrieval_error")
    if error:
        outcome = Outcome.ABSTAIN if error == "agent_budget_unavailable" else Outcome.ERROR
        return Answer(outcome, error)
    agent = state.get("agent")
    if agent and agent.stop is not AgentStop.COMPLETE:
        errors = {AgentStop.PLANNER_ERROR, AgentStop.TOOL_ERROR, AgentStop.UNKNOWN_USAGE}
        return Answer(Outcome.ERROR if agent.stop in errors else Outcome.ABSTAIN, agent.stop)
    verified = state.get("final_verification") or state["initial_verification"]
    decision = verified.decision
    if decision.route is Route.CLARIFY:
        return Answer(Outcome.CLARIFY, decision.reason)
    remaining = _remaining(state, context)
    if remaining.milliseconds == 0 or not remaining.covers(context.policy.generate_and_validate):
        return Answer(Outcome.ABSTAIN, "budget_exhausted")
    if decision.route is Route.GENERATE and verified.gate.plan is not None:
        return Answer(Outcome.ANSWER, decision.reason, verified.gate.plan)
    if EvidenceReason.CONFLICTING_EVIDENCE in verified.gate.reasons:
        return Answer(Outcome.ABSTAIN, EvidenceReason.CONFLICTING_EVIDENCE)
    if decision.route is Route.READ:
        return Answer(Outcome.ABSTAIN, "escalation_disabled")
    return Answer(Outcome.ABSTAIN, decision.reason)


class Workflow:
    """Compile once, then run each request with a fresh graph state and deadline."""

    def __init__(
        self, index: RetrievalIndex, policy: RoutingPolicy, *, planner: Planner | None = None,
        limits: AgentLimits = AgentLimits(), clock: Callable[[], int] = perf_counter_ns,
    ) -> None:
        self.index = index
        self.policy = policy
        self.planner = planner
        self.limits = limits
        self.clock = clock
        graph = StateGraph(_State, context_schema=_Context)
        graph.add_node("retrieve_hybrid", _retrieve_hybrid)
        graph.add_node("navigate", _navigate)
        graph.add_node("verify", _verify)
        graph.add_node("read_more", _navigate)
        graph.add_node("reverify", _verify)
        graph.add_node("finish", _finish)
        graph.add_conditional_edges(START, _entry)
        graph.add_edge("retrieve_hybrid", "verify")
        graph.add_edge("navigate", "verify")
        graph.add_conditional_edges("verify", _after_verify)
        graph.add_edge("read_more", "reverify")
        graph.add_edge("reverify", "finish")
        graph.add_edge("finish", END)
        self._graph = graph.compile()

    def run(self, request: Request) -> Run:
        start = self.clock()
        context = _Context(self.index, self.planner, self.policy, self.limits, self.clock, start)
        state = self._graph.invoke({"request": request}, context=context)
        return Run(
            state["answer"], state.get("initial_verification"), state.get("final_verification"),
            state.get("evidence", ()), state.get("hybrid"), state.get("agent"),
            state["events"], _elapsed_ms(context, start),
        )
