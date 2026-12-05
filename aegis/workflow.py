"""LangGraph orchestration for the hybrid, READ, agentic and adaptive systems."""

import operator
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from time import perf_counter_ns
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from aegis.evidence import CellAddress, EvidencePlan, EvidenceReason, EvidenceSpan, QuerySpec
from aegis.lookup import LookupResult, evaluate_lookup
from aegis.navigation import AgentLimits, AgentRun, AgentStop, Planner, run_agent
from aegis.retrieval import RetrievalIndex, ScopeCatalog, ScopePacket, ScopePacketStatus, SearchMode, SearchTrace
from aegis.routing import LookupStage, Resources, Route, RouteReason, RoutingPolicy, has_recoverable_gap
from aegis.scope_resolution import ScopeResolution, ScopeResolver


class SystemMode(StrEnum):
    HYBRID = "hybrid"
    READ = "read"
    AGENTIC_RAG = "agentic_rag"
    AEGIS = "aegis"


class TextStrategy(StrEnum):
    HYBRID_READ = "hybrid_read"
    SCOPED_READ = "scoped_read"
    SCOPE_ONLY = "scope_only"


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
    initial_elapsed_ns: int | None = None
    scope_packet: ScopePacket | None = None


@dataclass(frozen=True)
class TextRun:
    resolution: ScopeResolution
    run: Run


@dataclass(frozen=True)
class PairedRun:
    hybrid: Run
    expanded: Run | None
    with_read: Run | None
    read_unobserved: str | None
    adaptive: Run


@dataclass(frozen=True)
class ExpansionRun:
    narrow: Run
    narrow_read: Run
    wide_fixed: Run
    expand_local: Run
    expand_read: Run
    expanded: bool
    observed_narrow_read: Run | None = None
    read_unobserved: str | None = None


@dataclass(frozen=True)
class ScopeComparison:
    narrow: Run
    narrow_read: Run
    expand_read: Run
    scope_read: Run
    scope_only: Run


@dataclass(frozen=True)
class _Context:
    index: RetrievalIndex
    planner: Planner | None
    policy: RoutingPolicy
    limits: AgentLimits
    clock: Callable[[], int]
    started_ns: int
    scope_catalog: ScopeCatalog | None


class _State(TypedDict, total=False):
    request: Request
    hybrid: SearchTrace
    agent: AgentRun
    retrieval_error: str
    lookup_scope: bool
    scope_packet: ScopePacket
    evidence: tuple[EvidenceSpan, ...]
    initial_verification: LookupResult
    initial_elapsed_ns: int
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


def _entry(state: _State) -> Literal["verify", "retrieve_hybrid", "retrieve_scope", "navigate", "read_more"]:
    request = state["request"]
    if "initial_verification" in state:
        return "read_more"
    if request.spec.scope.missing_fields():
        return "verify"
    if state.get("lookup_scope"):
        return "retrieve_scope"
    if "hybrid" in state:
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


def _retrieve_scope(state: _State, runtime: Runtime[_Context]) -> _State:
    context = runtime.context
    start = context.clock()
    remaining = _remaining(state, context)
    if not remaining.milliseconds or not remaining.covers(context.policy.generate_and_validate):
        return {"events": (Event("scope", 0, "budget_exhausted"),)}
    assert context.scope_catalog is not None
    spec = state["request"].spec
    reference = {"reference": spec.reference} if spec.reference is not None else {}
    packet = context.index.pack_scope(
        context.scope_catalog, spec.scope, max_cells=context.limits.cells, **reference,
    )
    return {
        "scope_packet": packet, "evidence": packet.citations,
        "events": (Event("scope", _elapsed_ms(context, start), packet.status),),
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
    update = {
        field: result,
        "events": (Event("reverify" if after_read else "verify", _elapsed_ms(context, start),
                         result.decision.route),),
    }
    if not after_read:
        update["initial_elapsed_ns"] = context.clock() - context.started_ns
    return update


def _after_verify(state: _State) -> Literal["read_more", "finish"]:
    if _scope_stop(state):
        return "finish"
    if (state["request"].mode is SystemMode.AEGIS and not state.get("retrieval_error")
            and state["initial_verification"].decision.route is Route.READ):
        return "read_more"
    return "finish"


def _scope_stop(state: _State) -> ScopePacketStatus | None:
    packet = state.get("scope_packet")
    if packet and packet.status in (ScopePacketStatus.ABSENT_FROM_SNAPSHOT, ScopePacketStatus.PACKET_LIMIT):
        return packet.status
    return None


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
    stop = _scope_stop(state)
    if stop:
        return Answer(Outcome.ABSTAIN, stop)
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
        scope_catalog: ScopeCatalog | None = None,
    ) -> None:
        self.index = index
        self.policy = policy
        self.planner = planner
        self.limits = limits
        self.clock = clock
        if scope_catalog is not None and scope_catalog.snapshot is not index.snapshot:
            raise ValueError("The scope catalog must use the retrieval snapshot")
        self.scope_catalog = scope_catalog
        graph = StateGraph(_State, context_schema=_Context)
        graph.add_node("retrieve_hybrid", _retrieve_hybrid)
        graph.add_node("retrieve_scope", _retrieve_scope)
        graph.add_node("navigate", _navigate)
        graph.add_node("verify", _verify)
        graph.add_node("read_more", _navigate)
        graph.add_node("reverify", _verify)
        graph.add_node("finish", _finish)
        graph.add_conditional_edges(START, _entry)
        graph.add_edge("retrieve_hybrid", "verify")
        graph.add_edge("retrieve_scope", "verify")
        graph.add_edge("navigate", "verify")
        graph.add_conditional_edges("verify", _after_verify)
        graph.add_edge("read_more", "reverify")
        graph.add_edge("reverify", "finish")
        graph.add_edge("finish", END)
        self._graph = graph.compile()

    def run(self, request: Request) -> Run:
        return self._invoke({"request": request}, self.clock())

    def run_text(
        self, question: str, budget: Resources, resolver: ScopeResolver,
        *, strategy: TextStrategy = TextStrategy.SCOPED_READ, reference: CellAddress | None = None,
    ) -> TextRun:
        """Resolve the question and run the selected route under the same deadline."""
        if not isinstance(strategy, TextStrategy):
            raise ValueError(f"Unknown text strategy: {strategy}")
        if resolver.snapshot_sha256 != self.index.snapshot.sha256:
            raise ValueError("The resolver must use the retrieval snapshot")
        if strategy is not TextStrategy.HYBRID_READ and self.scope_catalog is None:
            raise ValueError("The text strategy requires a scope catalog")
        started = self.clock()
        resolution = resolver.resolve(question)
        if reference is not None:
            resolution = replace(resolution, spec=replace(resolution.spec, reference=reference))
        mode = SystemMode.AEGIS if strategy is TextStrategy.HYBRID_READ else SystemMode.HYBRID
        request = Request(question, resolution.spec, mode, budget)
        state = _State(
            request=request, lookup_scope=strategy is TextStrategy.SCOPE_ONLY,
            events=(Event("resolve_scope", (self.clock() - started) / 1_000_000),),
        )
        run = self._invoke(state, started)
        if strategy is TextStrategy.SCOPED_READ:
            run = self._scope_after_hybrid(request, run) or run
        return TextRun(resolution, run)

    def _invoke(self, state: _State, started_ns: int) -> Run:
        context = _Context(self.index, self.planner, self.policy, self.limits, self.clock, started_ns, self.scope_catalog)
        state = self._graph.invoke(state, context=context)
        return Run(
            state["answer"], state.get("initial_verification"), state.get("final_verification"),
            state.get("evidence", ()), state.get("hybrid"), state.get("agent"),
            state["events"], _elapsed_ms(context, started_ns), state.get("initial_elapsed_ns"), state.get("scope_packet"),
        )

    def _read_from(self, request: Request, run: Run) -> Run:
        prefix_ns = run.initial_elapsed_ns
        assert run.hybrid is not None and run.initial_verification is not None and prefix_ns is not None
        return self._invoke({
            "request": replace(request, mode=SystemMode.AEGIS),
            "hybrid": run.hybrid,
            "evidence": run.evidence,
            "initial_verification": run.initial_verification,
            "initial_elapsed_ns": prefix_ns,
            "events": run.events[:-1],
        }, self.clock() - prefix_ns)

    def _wide_gate(self, request: Request, trace: SearchTrace, *, prefix: Run | None = None) -> Run:
        if prefix is None:
            time_ms = trace.retrieval_ms
            events = (Event("hybrid_repack", time_ms),)
        else:
            assert prefix.initial_elapsed_ns is not None and trace.packing_ms is not None
            time_ms = prefix.initial_elapsed_ns / 1_000_000 + trace.packing_ms
            events = (*prefix.events[:-1], Event("hybrid_repack", trace.packing_ms))
        return self._invoke({
            "request": request, "hybrid": trace, "evidence": trace.citations, "events": events,
        }, self.clock() - round(time_ms * 1_000_000))

    def _require_comparison(self, expanded_seed_k: int) -> None:
        if self.planner is None:
            raise ValueError("A paired diagnostic requires a planner")
        if not self.index.config.seed_k < expanded_seed_k <= self.index.config.candidate_k:
            raise ValueError("Expected seed_k < expanded_seed_k <= candidate_k")

    def _observe_narrow_read(self, request: Request, hybrid: Run) -> tuple[Run | None, str | None]:
        initial = hybrid.initial_verification
        prefix_ns = hybrid.initial_elapsed_ns
        if initial is None or prefix_ns is None:
            raise RuntimeError("Hybrid run omitted its initial verification")
        if hybrid.hybrid is None:
            reason = "clarification" if initial.decision.route is Route.CLARIFY else "no_hybrid_trace"
            return None, reason

        remaining_ns = request.budget.milliseconds * 1_000_000 - prefix_ns
        reserve = self.policy.generate_and_validate
        min_time_ns = (reserve.milliseconds + self.limits.verification_ms) * 1_000_000
        if EvidenceReason.INVALID_PROVENANCE in initial.gate.reasons:
            return None, "invalid_provenance"
        if (remaining_ns <= min_time_ns or not request.budget.covers(reserve)
                or self.policy.read_and_reverify.milliseconds <= self.limits.verification_ms):
            return None, "insufficient_diagnostic_budget"
        return self._read_from(request, hybrid), None

    def compare(self, request: Request, *, expanded_seed_k: int = 16) -> PairedRun:
        """Observe both continuations from one hybrid search and one initial gate."""
        self._require_comparison(expanded_seed_k)
        base = replace(request, mode=SystemMode.HYBRID)
        hybrid = self.run(base)
        with_read, reason = self._observe_narrow_read(base, hybrid)
        if hybrid.hybrid is None:
            return PairedRun(hybrid, None, None, reason, hybrid)
        assert hybrid.initial_verification is not None
        expanded_trace = self.index.repack_hybrid(hybrid.hybrid, expanded_seed_k)
        expanded = self._wide_gate(base, expanded_trace)
        adaptive = hybrid
        if hybrid.initial_verification.decision.route is Route.READ:
            if with_read is None:
                adaptive = replace(
                    hybrid, answer=Answer(Outcome.ABSTAIN, "agent_budget_unavailable"),
                )
            else:
                adaptive = with_read
        return PairedRun(hybrid, expanded, with_read, reason, adaptive)

    def compare_expansion(
        self, request: Request, *, expanded_seed_k: int = 16, observe_read: bool = False,
    ) -> ExpansionRun:
        """Compare policies on one ranking and optionally observe narrow READ after the arms."""
        self._require_comparison(expanded_seed_k)
        base = replace(request, mode=SystemMode.HYBRID)
        result = self._compare_expansion(base, expanded_seed_k)
        if not observe_read:
            return result
        if result.narrow_read is not result.narrow:
            return replace(result, observed_narrow_read=result.narrow_read)
        observed, reason = self._observe_narrow_read(base, result.narrow)
        return replace(result, observed_narrow_read=observed, read_unobserved=reason)

    def compare_scope(self, request: Request, *, expanded_seed_k: int = 16) -> ScopeComparison:
        """Compare scope recovery with the paired 5.2 routes on a single hybrid search."""
        if self.scope_catalog is None:
            raise ValueError("A scope comparison requires a scope catalog")
        compared = self.compare_expansion(request, expanded_seed_k=expanded_seed_k)
        narrow = compared.narrow
        scope_only = self._invoke({
            "request": replace(request, mode=SystemMode.HYBRID), "lookup_scope": True,
        }, self.clock())
        scope_read = self._scope_after_hybrid(request, narrow) or compared.narrow_read
        return ScopeComparison(narrow, compared.narrow_read, compared.expand_read, scope_read, scope_only)

    def _scope_after_hybrid(self, request: Request, narrow: Run) -> Run | None:
        initial = narrow.initial_verification
        if narrow.hybrid is not None and initial is not None and (
            initial.decision.route is Route.GENERATE
            or (
                initial.decision.reason is not RouteReason.BUDGET_EXHAUSTED
                and has_recoverable_gap(initial.gate)
            )
        ):
            assert narrow.initial_elapsed_ns is not None
            return self._invoke({
                "request": replace(request, mode=SystemMode.AEGIS),
                "lookup_scope": True, "hybrid": narrow.hybrid, "events": narrow.events[:-1],
            }, self.clock() - narrow.initial_elapsed_ns)
        return None

    def _compare_expansion(self, base: Request, expanded_seed_k: int) -> ExpansionRun:
        narrow = self.run(base)
        initial = narrow.initial_verification
        if narrow.hybrid is None or initial is None:
            return ExpansionRun(narrow, narrow, narrow, narrow, narrow, False)

        trace = self.index.repack_hybrid(narrow.hybrid, expanded_seed_k)
        wide_fixed = self._wide_gate(base, trace)
        narrow_read = (
            self._read_from(base, narrow) if initial.decision.route is Route.READ else narrow
        )
        should_expand = (
            initial.decision.route is not Route.CLARIFY
            and initial.decision.reason is not RouteReason.BUDGET_EXHAUSTED
            and has_recoverable_gap(initial.gate)
        )
        if not should_expand:
            return ExpansionRun(narrow, narrow_read, wide_fixed, narrow, narrow, False)

        expanded = self._wide_gate(base, trace, prefix=narrow)
        assert expanded.initial_verification is not None
        with_read = (
            self._read_from(base, expanded)
            if expanded.initial_verification.decision.route is Route.READ else expanded
        )
        return ExpansionRun(narrow, narrow_read, wide_fixed, expanded, with_read, True)
