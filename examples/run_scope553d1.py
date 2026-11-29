"""Replay frozen BGE packets and try to resolve only the missing concept."""

import argparse
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import perf_counter_ns
from typing import Literal

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceSpan, GateResult, LookupScope, QuerySpec, verify_lookup
from aegis.scope_resolution import ResolutionBasis, ScopeResolution, ScopeResolver, _normalize
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope553a import EXPERIMENT as RETRIEVAL_EXPERIMENT


EXPERIMENT = "aegis-frozen-concept-repair-v1"
MIN_SHARED_TERMS = 2
_STOP_WORDS = frozenset("""
    a an and are as at by did do does for from how in is it many might of on or per the to
    was were what when where which who why with would year years
""".split())
_UNIT_SCALE = r"(?:hundred|thousand|million|billion|trillion|10\s+\d+)"


@dataclass(frozen=True)
class ConceptCandidate:
    concept: str
    shared_terms: tuple[str, ...]


@dataclass(frozen=True)
class IntentCheck:
    outcome: Literal["supported", "clarify", "abstain"]
    reason: str
    requested_concept: str | None = None


IntentGuard = Callable[[str, LookupScope, DocumentSnapshot, tuple[ConceptCandidate, ...], str], IntentCheck]


@dataclass(frozen=True)
class RepairResult:
    reason: str
    candidates: tuple[ConceptCandidate, ...] = ()
    proposal: str | None = None
    gate: GateResult | None = None
    intent: IntentCheck | None = None


def _terms(text: str) -> set[str]:
    return {word for word in _normalize(text).split() if len(word) >= 2 and word.isalpha()} - _STOP_WORDS


def _scaled_unit_mention(text: str, unit: str) -> bool:
    normalized_unit = _normalize(unit)
    if not normalized_unit:
        return False
    return re.search(rf"\b{_UNIT_SCALE}\s+(?:of\s+)?{re.escape(normalized_unit)}\b", _normalize(text)) is not None


def repair_concept(
    question: str, resolution: ScopeResolution, snapshot: DocumentSnapshot, packet: Sequence[EvidenceSpan],
    *, intent_guard: IntentGuard | None = None,
) -> RepairResult:
    scope = resolution.spec.scope
    if scope.missing_fields() != ("concept",):
        return RepairResult("ineligible_scope")
    assert scope.unit is not None
    if _scaled_unit_mention(question, scope.unit):
        return RepairResult("scaled_unit_unresolved")
    concept_field = next(field for field in resolution.fields if field.field == "concept")
    if concept_field.basis is not ResolutionBasis.MISSING:
        return RepairResult("resolver_veto")

    labels = set()
    for span in packet:
        cell = snapshot.resolve(span)
        if cell is None:
            return RepairResult("invalid_provenance")
        if cell.scope.concept is not None and replace(cell.scope, concept=None) == scope:
            labels.add(cell.scope.concept)
    if not labels:
        return RepairResult("no_compatible_cell")

    known_terms = set().union(*(_terms(value) for value in asdict(scope).values() if value is not None))
    question_terms = _terms(question) - known_terms
    candidates = tuple(
        ConceptCandidate(label, tuple(sorted(question_terms & _terms(label))))
        for label in sorted(labels)
    )
    supported = [candidate.concept for candidate in candidates if len(candidate.shared_terms) >= MIN_SHARED_TERMS]
    if not supported:
        return RepairResult("insufficient_question_support", candidates)
    if len(supported) > 1:
        return RepairResult("competing_concepts", candidates)
    concept = supported[0]
    intent = intent_guard(question, scope, snapshot, candidates, concept) if intent_guard else None
    if intent is not None and intent.outcome != "supported":
        return RepairResult("intent_rejected", candidates, concept, intent=intent)
    gate = verify_lookup(QuerySpec(replace(scope, concept=concept)), snapshot, packet)
    return RepairResult("verified" if gate.plan is not None else "verifier_rejected", candidates, concept, gate, intent)


def _span(item: dict) -> EvidenceSpan:
    return EvidenceSpan(item["document_id"], item["snapshot_sha256"], CellAddress(**item["address"]), item["text"])


def _repair_record(result: RepairResult) -> dict:
    gate = result.gate
    plan = gate.plan if gate is not None else None
    record = {
        "reason": result.reason, "candidates": [asdict(item) for item in result.candidates],
        "proposal": result.proposal,
        "gate": {"status": gate.status, "reasons": gate.reasons} if gate is not None else None,
        "fact": {"value": str(plan.value), "unit": plan.scope.unit,
                 "citations": [asdict(span) for span in plan.citations]} if plan is not None else None,
    }
    if result.intent is not None:
        record["intent"] = asdict(result.intent)
    return record


def replay(raw_trace: bytes, corpus_path: Path, *, intent_guard: IntentGuard | None = None):
    corpus, digest = load_corpus(corpus_path)
    rows = iter(json.loads(line) for line in raw_trace.decode("utf-8-sig").splitlines())
    header = next(rows, {})
    doc_ids = [doc["id"] for doc in corpus["documents"]]
    checks = {"type": "collection", "schema": RETRIEVAL_EXPERIMENT, "corpus_sha256": digest,
              "document_ids": doc_ids, "resolver": ScopeResolver.version}
    if any(header.get(name) != value for name, value in checks.items()):
        raise ValueError("Expected the 5.5.3 A retrieval trace for this corpus")
    yield {
        "type": "collection", "schema": EXPERIMENT, "corpus_sha256": digest,
        "source_trace_sha256": hashlib.sha256(raw_trace).hexdigest(), "source_mode": "bge",
        "encoder": header["encoder"], "min_shared_terms": MIN_SHARED_TERMS,
        "planner_calls": 0, "known_usd_micros": 0,
    }
    for doc in corpus["documents"]:
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, question_hash = load_questions(corpus_path.parent / doc["questions"])
        manifest = next(rows, {})
        expected = {"type": "manifest", "document_id": doc["id"], "snapshot_sha256": snapshot.sha256,
                    "questions_sha256": question_hash, "case_ids": [question["id"] for question in questions]}
        if snapshot.document_id != doc["id"] or any(manifest.get(k) != v for k, v in expected.items()):
            raise ValueError(f"Unexpected snapshot or question manifest for {doc['id']}")
        resolver = ScopeResolver(snapshot)
        yield expected
        for question in questions:
            row = next(rows, {})
            if (row.get("type") != "case" or row.get("id") != question["id"]
                    or row.get("question") != question["text"]):
                raise ValueError(f"Unexpected replay inputs for {doc['id']}/{question['id']}")
            resolution = resolver.resolve(question["text"])
            scope = asdict(resolution.spec.scope)
            if scope != row["scope"] or row["entity_filter"] != scope["entity"]:
                raise ValueError(f"Inferred scope differs for {doc['id']}/{question['id']}")
            trace = row["retrieval"]["bge"]["trace"]
            packet = tuple(_span(item) for item in trace["citations"]) if trace is not None else ()
            start = perf_counter_ns()
            result = repair_concept(question["text"], resolution, snapshot, packet, intent_guard=intent_guard)
            elapsed_ms = (perf_counter_ns() - start) / 1_000_000
            yield {
                "type": "case", "id": question["id"], "question": question["text"], "scope": scope,
                "eligible": resolution.spec.scope.missing_fields() == ("concept",),
                "added_ms": elapsed_ms, "repair": _repair_record(result),
            }
    if next(rows, None) is not None:
        raise ValueError("Unexpected entries after final document")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("retrieval_trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    args = parser.parse_args()
    for record in replay(args.retrieval_trace.read_bytes(), args.corpus):
        print(json.dumps(record))


if __name__ == "__main__":
    main()
