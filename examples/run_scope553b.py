"""Measure forced READ with partial scope and a frozen local planner."""

import argparse
import json
import platform
import re
import unicodedata
from dataclasses import asdict, fields
from pathlib import Path
from time import perf_counter_ns

from aegis.evidence import LookupScope, QuerySpec
from aegis.navigation import (
    AgentLimits, Finish, Grep, Locator, Outline, PlannerReply, PlannerRequest, ReadRange, run_agent,
)
from aegis.retrieval import RetrievalIndex
from aegis.routing import Resources
from aegis.scope_resolution import ScopeResolver
from examples.run_lookup import DEMO_POLICY, load_snapshot
from examples.run_scope54 import SCOPE54, build_encoder, load_corpus, load_questions
from examples.run_scope553a import CONFIG


EXPERIMENT = "aegis-forced-read-v1"
PLANNER = "partial-scope-read-v1"
LIMITS = AgentLimits()
WINDOW_RADIUS = 2
READ_BUDGET = Resources(
    DEMO_POLICY.read_and_reverify.milliseconds - LIMITS.verification_ms,
    DEMO_POLICY.read_and_reverify.tokens, DEMO_POLICY.read_and_reverify.usd_micros,
)
_SCOPE_FIELDS = tuple(field.name for field in fields(LookupScope) if field.name != "entity")
_STOP_WORDS = frozenset("""
    about after against along also among and any are around before between both can could did does
    during each either find for from give had has have how into line list many may much name near
    need number one only other out please provide report say section should show specify state
    table than that the their them then there these they this those through time total under use
    used value was were what when where which who whose why will with within would
""".split())


def _significant_words(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return {word for word in re.findall(r"[^\W\d_]+", normalized)
            if len(word) >= 3 and word not in _STOP_WORDS}


def choose_anchor(question: str, headings: tuple[str, ...]) -> str | None:
    words = _significant_words(question)
    heading_words = _significant_words(" ".join(headings))
    return min(words, key=lambda word: (word not in heading_words, -len(word), word), default=None)


def _scope_order(locator: Locator, scope: LookupScope) -> tuple[int, int]:
    comparable = [(getattr(scope, field), getattr(locator.scope, field)) for field in _SCOPE_FIELDS
                  if getattr(scope, field) is not None and getattr(locator.scope, field) is not None]
    return sum(a != b for a, b in comparable), -sum(a == b for a, b in comparable)


def _first_locator(locations: tuple[Locator, ...], scope: LookupScope) -> Locator:
    return min(locations, key=lambda item: (*_scope_order(item, scope), item.address))


def partial_scope_planner(request: PlannerRequest) -> PlannerReply:
    history, scope = request.history, request.spec.scope
    action = Finish(tuple(span.address for exchange in history for span in exchange.result.citations))
    if not history:
        action = Outline()
    elif len(history) == 1:
        anchor = scope.concept or choose_anchor(request.question, history[0].result.sections)
        if anchor:
            action = Grep(anchor)
    elif len(history) == 2 and history[-1].result.locations:
        address = _first_locator(history[-1].result.locations, scope).address
        action = ReadRange(address.page, max(1, address.line - WINDOW_RADIUS), address.line + WINDOW_RADIUS)
    return PlannerReply(action, tokens=0, usd_micros=0)


def read_evidence(index: RetrievalIndex, question: str, spec: QuerySpec) -> dict:
    started = perf_counter_ns()
    agent = run_agent(
        question, spec, index, partial_scope_planner, dense=False, limits=LIMITS, budget=READ_BUDGET,
        clock=perf_counter_ns, deadline_ns=started + READ_BUDGET.milliseconds * 1_000_000,
        allow_unknown_entity=True,
    )
    seeds = ()
    if agent.citations:
        grep, read = agent.history[1:]
        anchor = _first_locator(grep.result.locations, spec.scope).address
        observed = {span.address for span in agent.citations}
        ordered = sorted(
            (item for item in read.result.locations if item.address in observed),
            key=lambda item: (*_scope_order(item, spec.scope), abs(item.address.line - anchor.line), item.address),
        )
        seeds = tuple(item.address for item in ordered[:CONFIG.seed_k])
    citations, exclusions, tokens = index._pack(seeds)
    elapsed_ms = (perf_counter_ns() - started) / 1_000_000
    return {
        "stop": agent.stop, "last_action": agent.last_action, "planner_calls": agent.model_calls,
        "tool_calls": agent.tool_calls, "known_tokens": agent.known_tokens, "known_usd_micros": agent.known_usd_micros,
        "usage_complete": agent.usage_complete, "elapsed_ms": elapsed_ms,
        "history": [{"tool": item.call.name, "arguments": asdict(item.call), "result": asdict(item.result),
                     "elapsed_ms": item.elapsed_ms} for item in agent.history],
        "packet": {"seeds": [asdict(address) for address in seeds], "citations": [asdict(span) for span in citations],
                   "exclusions": [asdict(item) for item in exclusions], "tokens": tokens},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    args = parser.parse_args()
    corpus, digest = load_corpus(args.corpus)
    encoder, load_ms = build_encoder(args.encoder, args.offline_encoder)
    print(json.dumps({
        "type": "collection", "schema": EXPERIMENT, "split": corpus["split"], "corpus_sha256": digest,
        "document_ids": [doc["id"] for doc in corpus["documents"]], "config": asdict(CONFIG),
        "resolver": ScopeResolver.version, "encoder": encoder.tokenizer_id, "encoder_load_ms": load_ms,
        "planner": PLANNER, "read_budget": asdict(READ_BUDGET), "limits": asdict(LIMITS), "radius": WINDOW_RADIUS,
        "python": platform.python_version(),
    }))
    for doc in corpus["documents"]:
        snapshot = load_snapshot(args.corpus.parent / doc["document"])
        if snapshot.document_id != doc["id"]:
            raise ValueError(f"Unexpected snapshot ID for {doc['id']}")
        questions, questions_hash = load_questions(args.corpus.parent / doc["questions"])
        index = RetrievalIndex(snapshot, encoder, config=CONFIG)
        resolver = ScopeResolver(snapshot)
        print(json.dumps({
            "type": "manifest", "document_id": doc["id"], "group": doc["group"],
            "snapshot_sha256": snapshot.sha256, "questions_sha256": questions_hash,
            "case_ids": [question["id"] for question in questions],
        }))
        for question in questions:
            started = perf_counter_ns()
            spec = resolver.resolve(question["text"]).spec
            resolve_ms = (perf_counter_ns() - started) / 1_000_000
            print(json.dumps({
                "type": "case", "id": question["id"], "question": question["text"],
                "scope": asdict(spec.scope), "entity_filter": spec.scope.entity, "resolve_ms": resolve_ms,
                "read": read_evidence(index, question["text"], spec),
            }))


if __name__ == "__main__":
    main()
