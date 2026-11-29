"""Bounded document navigation and a provider independent planner contract."""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Protocol

from aegis.billing import BudgetDenied
from aegis.evidence import CellAddress, EvidenceSpan, LookupScope, QuerySpec
from aegis.retrieval import RetrievalIndex, SearchMode, render_fragment
from aegis.routing import Resources


@dataclass(frozen=True)
class Outline:
    name: ClassVar[str] = "outline"


@dataclass(frozen=True)
class Grep:
    query: str
    name: ClassVar[str] = "grep"


@dataclass(frozen=True)
class ReadRange:
    page: int
    start_line: int
    end_line: int
    name: ClassVar[str] = "read_range"


@dataclass(frozen=True)
class DenseSearch:
    query: str
    name: ClassVar[str] = "dense_search"


@dataclass(frozen=True)
class Finish:
    addresses: tuple[CellAddress, ...]
    name: ClassVar[str] = "finish"


@dataclass(frozen=True)
class InvalidAction:
    name: ClassVar[str] = "invalid_action"


type Tool = Outline | Grep | ReadRange | DenseSearch
type Action = Tool | Finish | InvalidAction


@dataclass(frozen=True)
class Locator:
    address: CellAddress
    scope: LookupScope


@dataclass(frozen=True)
class Observation:
    sections: tuple[str, ...] = ()
    locations: tuple[Locator, ...] = ()
    citations: tuple[EvidenceSpan, ...] = ()


@dataclass(frozen=True)
class ToolExchange:
    call: Tool
    result: Observation
    elapsed_ms: float


@dataclass(frozen=True)
class PlannerRequest:
    question: str
    spec: QuerySpec
    unresolved: tuple[str, ...]
    tools: tuple[str, ...]
    history: tuple[ToolExchange, ...]
    remaining: Resources


@dataclass(frozen=True)
class PlannerReply:
    action: Action
    tokens: int | None
    usd_micros: int | None


class Planner(Protocol):
    def __call__(self, request: PlannerRequest) -> PlannerReply: ...


class AgentStop(StrEnum):
    COMPLETE = "complete"
    DEADLINE = "deadline"
    RESOURCE_LIMIT = "resource_limit"
    CALL_LIMIT = "call_limit"
    TOOL_LIMIT = "tool_limit"
    EVIDENCE_LIMIT = "evidence_limit"
    UNOBSERVED_CITATION = "unobserved_citation"
    INVALID_TOOL = "invalid_tool"
    PLANNER_ERROR = "planner_error"
    TOOL_ERROR = "tool_error"
    UNKNOWN_USAGE = "unknown_usage"


@dataclass(frozen=True)
class AgentLimits:
    calls: int = 4
    tools: int = 12
    lines: int = 300
    cells: int = 64
    hits_per_tool: int = 16
    verification_ms: int = 10

    def __post_init__(self) -> None:
        if min(self.calls, self.tools, self.lines, self.cells, self.hits_per_tool,
               self.verification_ms) < 1:
            raise ValueError("Agent limits must be positive")


@dataclass(frozen=True)
class AgentRun:
    stop: AgentStop
    history: tuple[ToolExchange, ...]
    citations: tuple[EvidenceSpan, ...]
    model_calls: int
    tool_calls: int
    known_tokens: int
    known_usd_micros: int
    usage_complete: bool
    elapsed_ms: float
    last_action: str | None
    selected: tuple[CellAddress, ...]


_READ_TOOLS = (Outline, Grep, ReadRange)
_DENSE_TOOLS = (DenseSearch,)


class NavigationTools:
    def __init__(
        self, index: RetrievalIndex, spec: QuerySpec, limits: AgentLimits, *,
        allow_unknown_entity: bool = False,
    ) -> None:
        self.index = index
        self.limits = limits
        entity = spec.scope.entity
        self.cells = tuple(
            cell for cell in index.snapshot.cells
            if (allow_unknown_entity and entity is None) or cell.scope.entity in (None, entity)
        )
        self.entity = entity

    def execute(self, call: Tool) -> Observation:
        if isinstance(call, Outline):
            sections = sorted({c.scope.section for c in self.cells if c.scope.section})
            return Observation(sections=tuple(sections[:self.limits.hits_per_tool]))
        if isinstance(call, Grep):
            terms = re.findall(r"\w+", unicodedata.normalize("NFKC", call.query).casefold())
            if not terms:
                raise ValueError("Empty grep")
            hits = []
            for cell in self.cells:
                text = unicodedata.normalize("NFKC", render_fragment(cell).text).casefold()
                if all(term in text for term in terms):
                    hits.append(Locator(cell.address, cell.scope))
                    if len(hits) == self.limits.hits_per_tool:
                        break
            return Observation(locations=tuple(hits))
        if isinstance(call, ReadRange):
            if call.page < 1 or not 1 <= call.start_line <= call.end_line:
                raise ValueError("Invalid page or line range")
            cells = tuple(
                cell for cell in self.cells
                if cell.address.page == call.page and call.start_line <= cell.address.line <= call.end_line
            )
            return Observation(
                locations=tuple(Locator(cell.address, cell.scope) for cell in cells),
                citations=tuple(self.index.snapshot.cite(cell.address) for cell in cells),
            )
        trace = self.index.search(call.query, SearchMode.BGE, entity=self.entity)
        locations = tuple(
            Locator(cell.address, cell.scope)
            for span in trace.citations
            if (cell := self.index.snapshot.resolve(span)) is not None
        )
        return Observation(locations=locations, citations=trace.citations)


def run_agent(
    question: str, spec: QuerySpec, index: RetrievalIndex, planner: Planner,
    *, dense: bool, limits: AgentLimits, budget: Resources, clock: Callable[[], int],
    deadline_ns: int, unresolved: tuple[str, ...] = (),
    allow_unknown_entity: bool = False,
) -> AgentRun:
    """Collect only evidence actually returned by the allowed tools."""
    start = clock()
    deadline = min(deadline_ns, start + budget.milliseconds * 1_000_000)
    tools = _DENSE_TOOLS if dense else _READ_TOOLS
    names = tuple(tool.name for tool in tools)
    navigation = NavigationTools(index, spec, limits, allow_unknown_entity=allow_unknown_entity)
    history: list[ToolExchange] = []
    observed: dict[CellAddress, EvidenceSpan] = {}
    model_calls = tool_calls = tokens = cost = 0
    last_action = None

    def stop(
        reason: AgentStop, *, complete_usage: bool = True, selected: tuple[CellAddress, ...] = (),
    ) -> AgentRun:
        # Check all observed citations when a selection is valid, including competing values.
        evidence = tuple(observed.values()) if selected and reason is AgentStop.COMPLETE else ()
        return AgentRun(
            reason, tuple(history), evidence, model_calls, tool_calls, tokens, cost, complete_usage,
            (clock() - start) / 1_000_000, last_action, selected,
        )

    for _ in range(limits.calls):
        remaining_ns = deadline - clock()
        if remaining_ns <= 0:
            return stop(AgentStop.DEADLINE)
        remaining = Resources(
            (remaining_ns + 999_999) // 1_000_000, budget.tokens - tokens, budget.usd_micros - cost,
        )
        model_calls += 1
        try:
            reply = planner(PlannerRequest(question, spec, unresolved, names, tuple(history), remaining))
        except BudgetDenied:
            return stop(AgentStop.RESOURCE_LIMIT)
        except TimeoutError:
            return stop(AgentStop.DEADLINE, complete_usage=False)
        except Exception:
            return stop(AgentStop.PLANNER_ERROR, complete_usage=False)
        if not isinstance(reply, PlannerReply):
            return stop(AgentStop.PLANNER_ERROR, complete_usage=False)

        usage_valid = True
        if type(reply.tokens) is int and reply.tokens >= 0:
            tokens += reply.tokens
        else:
            usage_valid = False
        if type(reply.usd_micros) is int and reply.usd_micros >= 0:
            cost += reply.usd_micros
        else:
            usage_valid = False
        if not usage_valid:
            return stop(AgentStop.UNKNOWN_USAGE, complete_usage=False)
        if tokens > budget.tokens or cost > budget.usd_micros:
            return stop(AgentStop.RESOURCE_LIMIT)
        if clock() >= deadline:
            return stop(AgentStop.DEADLINE)
        action = reply.action
        last_action = getattr(action, "name", None)
        if isinstance(action, Finish):
            if any(address not in observed for address in action.addresses):
                return stop(AgentStop.UNOBSERVED_CITATION, selected=action.addresses)
            return stop(AgentStop.COMPLETE, selected=action.addresses)
        if not isinstance(action, tools):
            return stop(AgentStop.INVALID_TOOL)
        if tool_calls >= limits.tools:
            return stop(AgentStop.TOOL_LIMIT)
        if isinstance(action, ReadRange) and action.end_line - action.start_line + 1 > limits.lines:
            return stop(AgentStop.EVIDENCE_LIMIT)

        tool_calls += 1
        tool_start = clock()
        try:
            observation = navigation.execute(action)
        except Exception:
            return stop(AgentStop.TOOL_ERROR)
        new_evidence = {span.address: span for span in observation.citations}
        combined = observed | new_evidence
        lines = {(address.page, address.line) for address in combined}
        if len(combined) > limits.cells or len(lines) > limits.lines:
            return stop(AgentStop.EVIDENCE_LIMIT)
        history.append(ToolExchange(action, observation, (clock() - tool_start) / 1_000_000))
        observed = combined
    return stop(AgentStop.DEADLINE if clock() >= deadline else AgentStop.CALL_LIMIT)
