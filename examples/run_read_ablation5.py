"""Measure the marginal value of forced evidence navigation, without changing scope."""

import argparse
import hashlib
import json
import platform
from dataclasses import asdict, dataclass
from importlib.metadata import version
from itertools import zip_longest
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder, BGE_MODEL, BGE_REVISION
from aegis.evidence import EvidenceReason, EvidenceSpan, verify_lookup
from aegis.lookup import evaluate_lookup
from aegis.navigation import AgentStop, Finish, PlannerReply, run_agent
from aegis.retrieval import RetrievalIndex, SearchMode
from aegis.routing import LookupStage, Resources, Route
from aegis.scope_resolution import ScopeResolver
from examples.run_lookup import DEMO_POLICY, load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope553b import CONFIG, LIMITS, READ_BUDGET, _first_locator, _scope_order, partial_scope_planner
from examples.run_workflow import WORKFLOW_BUDGET, fixture_planner

ARMS = ("hybrid", "read", "agentic_rag", "hybrid_read")
SCHEMA = "aegis-read-ablation5-v1"
WEIGHTS_SHA256 = "c7c1988aae201f80cf91a5dbbd5866409503b89dcaba877ca6dba7dd0a5167d7"
ERRORS = {AgentStop.PLANNER_ERROR, AgentStop.TOOL_ERROR, AgentStop.UNKNOWN_USAGE,
          AgentStop.INVALID_TOOL, AgentStop.UNOBSERVED_CITATION}
VETOES = {EvidenceReason.CONFLICTING_EVIDENCE, EvidenceReason.INVALID_PROVENANCE,
          EvidenceReason.STRUCTURE_UNKNOWN, EvidenceReason.UNIT_UNKNOWN,
          EvidenceReason.UNSUPPORTED_NUMBER_FORMAT}


@dataclass(frozen=True)
class Observed:
    spans: tuple[EvidenceSpan, ...]
    stage: dict
    ready: bool


def clock_ms(start):
    return (perf_counter_ns() - start) / 1e6


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dense_planner(request):
    if request.history and all(value is None for value in asdict(request.spec.scope).values()):
        citations = tuple(span.address for item in request.history for span in item.result.citations)
        return PlannerReply(Finish(citations), tokens=0, usd_micros=0)
    return fixture_planner(request)


def hybrid(index, question, spec):
    start = perf_counter_ns()
    try:
        trace = index.search(question, SearchMode.HYBRID, entity=spec.scope.entity)
    except Exception as error:
        return Observed((), {"stop": "hybrid_error", "error": type(error).__name__,
                             "elapsed_ms": clock_ms(start)}, False)
    return Observed(trace.citations, {
        "stop": "complete", "elapsed_ms": clock_ms(start), "bm25_ms": trace.bm25_ms,
        "bge_ms": trace.bge_ms, "fusion_ms": trace.fusion_ms,
        "raw_packet_tokens": trace.packet_tokens, "seeds": [asdict(address) for address in trace.seeds],
    }, True)


def navigate(index, question, spec, *, dense, deadline):
    agent = run_agent(
        question, spec, index, dense_planner if dense else partial_scope_planner,
        dense=dense, limits=LIMITS, budget=READ_BUDGET, clock=perf_counter_ns,
        deadline_ns=deadline, allow_unknown_entity=True,
    )
    spans = agent.citations
    if spans and not dense:
        grep, read = agent.history[1:]
        anchor = _first_locator(grep.result.locations, spec.scope).address
        locators = sorted(read.result.locations, key=lambda item: (
            *_scope_order(item, spec.scope), abs(item.address.line - anchor.line), item.address,
        ))
        by_address = {span.address: span for span in spans}
        spans = tuple(by_address[item.address] for item in locators if item.address in by_address)
    return Observed(spans, {
        "stop": agent.stop, "elapsed_ms": agent.elapsed_ms, "planner_calls": agent.model_calls,
        "tool_calls": agent.tool_calls, "known_tokens": agent.known_tokens,
        "known_usd_micros": agent.known_usd_micros, "usage_complete": agent.usage_complete,
        "history": [{"tool": asdict(item.call) | {"name": item.call.name},
                     "observed": [asdict(span.address) for span in item.result.citations],
                     "locations": [asdict(location.address) for location in item.result.locations],
                     "sections": item.result.sections, "elapsed_ms": item.elapsed_ms}
                    for item in agent.history],
    }, agent.stop is AgentStop.COMPLETE)


def combine(primary, secondary):
    # Interleave observed citations without duplicates and apply one shared final budget.
    return tuple(dict.fromkeys(span for pair in zip_longest(primary, secondary)
                               for span in pair if span is not None))


def run_arm(index, resolver, question, arm):
    start = perf_counter_ns()
    resolution = resolver.resolve(question)
    spec = resolution.spec
    resolve_ms = clock_ms(start)
    deadline = start + (WORKFLOW_BUDGET.milliseconds - DEMO_POLICY.generate_and_validate.milliseconds
                        - LIMITS.verification_ms) * 1_000_000
    stages = {}
    if arm in {"hybrid", "hybrid_read"}:
        primary = hybrid(index, question, spec)
        stages["hybrid"] = primary.stage
    if arm != "hybrid":
        navigation = navigate(index, question, spec, dense=arm == "agentic_rag", deadline=deadline)
        stages["navigation"] = navigation.stage
    if arm == "hybrid":
        observed = primary.spans
    elif arm == "hybrid_read":
        observed = combine(primary.spans, navigation.spans)
    else:
        observed = navigation.spans

    addresses = tuple(span.address for span in observed[:CONFIG.seed_k])
    citations, skipped, tokens = index._pack(addresses)
    # A conflict or unresolved compatible cell seen by a tool still vetoes generation
    # when the ranked output packet omits it.
    all_gate = verify_lookup(spec, index.snapshot, observed)
    left_ms = max(0, int(WORKFLOW_BUDGET.milliseconds - clock_ms(start)))
    used_tokens = stages.get("navigation", {}).get("known_tokens", 0)
    used_usd = stages.get("navigation", {}).get("known_usd_micros", 0)
    budget = Resources(left_ms, max(0, WORKFLOW_BUDGET.tokens - used_tokens),
                       max(0, WORKFLOW_BUDGET.usd_micros - used_usd))
    verified = evaluate_lookup(
        spec, index.snapshot, citations, budget, DEMO_POLICY,
        stage=LookupStage.INITIAL if arm == "hybrid" else LookupStage.AFTER_READ,
    )
    statuses = {stage["stop"] for stage in stages.values()}
    failures = statuses - {"complete"}
    if left_ms == 0:
        failures.add(AgentStop.DEADLINE)
    vetoes = VETOES.intersection(all_gate.reasons)
    reason = verified.decision.reason
    outcome = "abstain"
    plan = None
    if failures:
        outcome = "error" if failures.intersection(ERRORS | {"hybrid_error"}) else "abstain"
        reason = sorted(failures)[0]
    elif verified.decision.route is Route.CLARIFY:
        outcome = "clarify"
    elif vetoes:
        reason = sorted(vetoes)[0]
    elif verified.decision.route is Route.GENERATE:
        outcome = "answer"
        plan = verified.gate.plan
    elapsed = clock_ms(start)
    return {
        "scope": asdict(spec.scope), "missing": spec.scope.missing_fields(),
        "elapsed_ms": elapsed, "resolve_ms": resolve_ms, "outcome": outcome, "reason": reason,
        "gate": verified.gate.status, "gate_reasons": verified.gate.reasons,
        "observed_gate": all_gate.status, "observed_gate_reasons": all_gate.reasons,
        "fact": {"value": str(plan.value), "unit": plan.scope.unit,
                 "citations": [asdict(span) for span in plan.citations]} if plan else None,
        "packet": {"observed": [asdict(span.address) for span in observed],
                   "citations": [asdict(span.address) for span in citations],
                   "token_exclusions": [asdict(item) for item in skipped], "tokens": tokens},
        "stages": stages,
    }


def emit(record):
    print(json.dumps(record, ensure_ascii=False, separators=(",", ":")), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", required=True, type=Path)
    args = parser.parse_args()
    weights_hash = sha(args.model_path / "model.safetensors")
    if weights_hash != WEIGHTS_SHA256:
        raise ValueError("Expected the frozen BGE checkpoint")
    path = SCOPE54 / "manifest.json"
    corpus, corpus_sha = load_corpus(path)
    encoder = BGEEncoder(local_files_only=True, model_path=args.model_path)
    emit({
        "type": "collection", "schema": SCHEMA, "arms": ARMS, "corpus_sha256": corpus_sha,
        "checkpoint_sha256": weights_hash, "model": BGE_MODEL, "revision": BGE_REVISION,
        "config": asdict(CONFIG), "policy": asdict(DEMO_POLICY), "budget": asdict(WORKFLOW_BUDGET),
        "navigation_budget": asdict(READ_BUDGET), "limits": asdict(LIMITS),
        "resolver": ScopeResolver.version, "planners": ["partial-scope-read-v1", "fixture-dense-v1"],
        "clock": "wall time from text to evidence plan, one worker, warm index, no external generation",
        "python": platform.python_version(), "torch": version("torch"),
        "transformers": version("transformers"), "provider_calls": 0,
    })
    for document in corpus["documents"]:
        snapshot = load_snapshot(path.parent / document["document"])
        questions, digest = load_questions(path.parent / document["questions"])
        index = RetrievalIndex(snapshot, encoder, config=CONFIG)
        resolver = ScopeResolver(snapshot)
        for arm in ARMS:
            run_arm(index, resolver, questions[0]["text"], arm)
        emit({"type": "manifest", "doc": document["id"], "snapshot_sha256": snapshot.sha256,
              "questions_sha256": digest, "scope_complete": document["scope_complete"]})
        for i, case in enumerate(questions):
            order = ARMS[i % len(ARMS):] + ARMS[:i % len(ARMS)]
            arms = {arm: run_arm(index, resolver, case["text"], arm) for arm in order}
            if any(row["scope"] != arms["hybrid"]["scope"] for row in arms.values()):
                raise AssertionError(f"Scope changed between arms: {document['id']}/{case['id']}")
            emit({"type": "case", "doc": document["id"], "id": case["id"], "arms": arms})


if __name__ == "__main__":
    main()
