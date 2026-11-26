"""Compose the verifier and router for a direct lookup."""

from collections.abc import Sequence
from dataclasses import dataclass

from aegis.evidence import DocumentSnapshot, EvidenceSpan, GateResult, QuerySpec, verify_lookup
from aegis.routing import LookupStage, Resources, RouteDecision, RoutingPolicy, choose_route


@dataclass(frozen=True)
class LookupResult:
    gate: GateResult
    decision: RouteDecision


def evaluate_lookup(
    spec: QuerySpec,
    snapshot: DocumentSnapshot,
    spans: Sequence[EvidenceSpan],
    budget: Resources,
    policy: RoutingPolicy,
    *,
    stage: LookupStage = LookupStage.INITIAL,
) -> LookupResult:
    gate = verify_lookup(spec, snapshot, spans)
    decision = choose_route(spec, gate, budget, policy, stage=stage)
    return LookupResult(gate, decision)
