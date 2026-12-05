"""Select the next step with a deterministic evidence and budget policy."""

from dataclasses import dataclass
from enum import StrEnum

from aegis.evidence import EvidenceReason, GateResult, GateStatus, QuerySpec


class Route(StrEnum):
    GENERATE = "generate"
    READ = "read"
    CLARIFY = "clarify"
    ABSTAIN = "abstain"


class RouteReason(StrEnum):
    EVIDENCE_VERIFIED = "evidence_verified"
    AMBIGUOUS_QUERY = "ambiguous_query"
    INVALID_PROVENANCE = "invalid_provenance"
    BUDGET_EXHAUSTED = "budget_exhausted"
    READ_BUDGET_UNAVAILABLE = "read_budget_unavailable"
    RECOVERABLE_EVIDENCE_GAP = "recoverable_evidence_gap"
    UNRESOLVED_EVIDENCE = "unresolved_evidence"
    READ_EXHAUSTED = "read_exhausted"
    NAVIGATION_EXHAUSTED = "navigation_exhausted"


class LookupStage(StrEnum):
    INITIAL = "initial"
    AFTER_READ = "after_read"
    AFTER_NAVIGATION = "after_navigation"


@dataclass(frozen=True)
class Resources:
    milliseconds: int
    tokens: int
    usd_micros: int

    def __post_init__(self) -> None:
        if min(self.milliseconds, self.tokens, self.usd_micros) < 0:
            raise ValueError("Resources must be nonnegative")

    def covers(self, required: "Resources") -> bool:
        return (
            self.milliseconds >= required.milliseconds
            and self.tokens >= required.tokens
            and self.usd_micros >= required.usd_micros
        )

    def __add__(self, other: "Resources") -> "Resources":
        return Resources(
            self.milliseconds + other.milliseconds,
            self.tokens + other.tokens,
            self.usd_micros + other.usd_micros,
        )


@dataclass(frozen=True)
class RoutingPolicy:
    read_and_reverify: Resources
    generate_and_validate: Resources
    version: str = "lookup-v1"


@dataclass(frozen=True)
class RouteDecision:
    route: Route
    reason: RouteReason
    policy_version: str
    missing_fields: tuple[str, ...] = ()


_RECOVERABLE_REASONS = frozenset({
    EvidenceReason.INSUFFICIENT_EVIDENCE,
    EvidenceReason.WRONG_SCOPE,
    EvidenceReason.WRONG_VALUE_KIND,
    EvidenceReason.WRONG_UNIT,
    EvidenceReason.STRUCTURE_UNKNOWN,
    EvidenceReason.UNIT_UNKNOWN,
    EvidenceReason.REFERENCE_NOT_OBSERVED,
    EvidenceReason.REFERENCE_TARGET_NOT_OBSERVED,
})


def has_recoverable_gap(gate: GateResult) -> bool:
    return gate.status is not GateStatus.PASS and _RECOVERABLE_REASONS.issuperset(gate.reasons)


def choose_route(
    spec: QuerySpec,
    gate: GateResult,
    budget: Resources,
    policy: RoutingPolicy,
    *,
    stage: LookupStage = LookupStage.INITIAL,
) -> RouteDecision:
    missing = spec.scope.missing_fields()
    if missing:
        return RouteDecision(Route.CLARIFY, RouteReason.AMBIGUOUS_QUERY, policy.version, missing)
    if EvidenceReason.INVALID_PROVENANCE in gate.reasons:
        return RouteDecision(Route.ABSTAIN, RouteReason.INVALID_PROVENANCE, policy.version)
    if not budget.covers(policy.generate_and_validate):
        return RouteDecision(Route.ABSTAIN, RouteReason.BUDGET_EXHAUSTED, policy.version)
    if gate.status is GateStatus.PASS:
        return RouteDecision(Route.GENERATE, RouteReason.EVIDENCE_VERIFIED, policy.version)
    if stage is LookupStage.AFTER_READ:
        return RouteDecision(Route.ABSTAIN, RouteReason.READ_EXHAUSTED, policy.version)
    if stage is LookupStage.AFTER_NAVIGATION:
        return RouteDecision(Route.ABSTAIN, RouteReason.NAVIGATION_EXHAUSTED, policy.version)
    if not has_recoverable_gap(gate):
        return RouteDecision(Route.ABSTAIN, RouteReason.UNRESOLVED_EVIDENCE, policy.version)
    if not budget.covers(policy.read_and_reverify + policy.generate_and_validate):
        return RouteDecision(Route.ABSTAIN, RouteReason.READ_BUDGET_UNAVAILABLE, policy.version)
    return RouteDecision(Route.READ, RouteReason.RECOVERABLE_EVIDENCE_GAP, policy.version)
