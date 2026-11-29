"""Replay BM25 over concept labels with a packet-only control and a catalog arm."""

import argparse
import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from math import isclose
from pathlib import Path
from time import perf_counter_ns

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope
from aegis.retrieval import BM25Index, Fragment
from examples.evaluate_scope553d1 import _decode
from examples.run_lookup import load_snapshot, parse_scope
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope553a import EXPERIMENT as SOURCE_SCHEMA
from examples.run_scope553d1 import _span, _terms
from examples.run_scope553d2 import EXPERIMENT as D2_SCHEMA


EXPERIMENT = "aegis-concept-catalog-ranking-v1"
ENRICHMENT_EXPERIMENT = "aegis-concept-description-ranking-v1"
DESCRIPTION_SCHEMA = "aegis-concept-descriptions-v1"
MIN_LEAD_TERMS = 2
LEAD_RATIO = 1.5


@dataclass(frozen=True)
class Candidate:
    concept: str
    score: float
    shared_terms: tuple[str, ...]
    in_packet: bool


class ConceptRanker:
    def __init__(self, snapshot: DocumentSnapshot, descriptions: Mapping[str, Sequence[str]] | None = None) -> None:
        labels = sorted({cell.scope.concept for cell in snapshot.cells if cell.scope.concept is not None})
        descriptions = descriptions or {}
        if not descriptions.keys() <= set(labels):
            raise ValueError("Description contains a concept outside the existing catalog")
        self.addresses = {label: CellAddress(1, i, 1) for i, label in enumerate(labels, 1)}
        self.labels = {address: label for label, address in self.addresses.items()}
        self.terms = {label: _terms(label) | set(descriptions.get(label, ())) for label in labels}
        self.compatible: dict[LookupScope, set[str]] = defaultdict(set)
        for cell in snapshot.cells:
            if cell.scope.concept is not None:
                self.compatible[replace(cell.scope, concept=None)].add(cell.scope.concept)
        self.index = BM25Index([
            Fragment(address, None, " ".join(sorted(self.terms[label])))
            for label, address in self.addresses.items()
        ])

    def rank(
        self, question: str, scope: LookupScope, packet: set[str], *, catalog: bool,
    ) -> tuple[Candidate, ...]:
        if scope.missing_fields() != ("concept",):
            return ()
        known = set().union(*(_terms(value) for value in asdict(scope).values() if value is not None))
        terms = _terms(question) - known
        labels = self.compatible.get(scope, set())
        allowed = labels if catalog else labels & packet
        addresses = {self.addresses[label] for label in allowed}
        scores = self.index.search(" ".join(sorted(terms)), addresses, len(addresses))
        ranking = []
        for hit in scores:
            label = self.labels[hit.address]
            ranking.append(Candidate(label, hit.score, tuple(sorted(terms & self.terms[label])), label in packet))
        return tuple(ranking)


def strong_lead(ranking: tuple[Candidate, ...]) -> bool:
    return bool(
        ranking and len(ranking[0].shared_terms) >= MIN_LEAD_TERMS
        and (len(ranking) == 1 or ranking[0].score >= LEAD_RATIO * ranking[1].score)
    )


def _matches(row: dict, expected: dict) -> bool:
    return all(row.get(key) == value for key, value in expected.items())


def replay(raw_source: bytes, raw_d2: bytes, corpus_path: Path, *, raw_descriptions: bytes | None = None):
    source, d2 = _decode(raw_source), _decode(raw_d2)
    corpus, corpus_hash = load_corpus(corpus_path)
    source_hash = hashlib.sha256(raw_source).hexdigest()
    if not source or not d2 or not _matches(source[0], {
        "schema": SOURCE_SCHEMA, "corpus_sha256": corpus_hash,
        "document_ids": [doc["id"] for doc in corpus["documents"]],
    }) or not _matches(d2[0], {
        "schema": D2_SCHEMA, "corpus_sha256": corpus_hash, "source_trace_sha256": source_hash, "source_mode": "bge",
    }):
        raise ValueError("Expected paired source and D.2 traces")
    header = {
        "type": "collection", "schema": EXPERIMENT, "corpus_sha256": corpus_hash, "source_sha256": source_hash,
        "d2_sha256": hashlib.sha256(raw_d2).hexdigest(), "min_lead_terms": MIN_LEAD_TERMS, "lead_ratio": LEAD_RATIO,
        "planner_calls": 0, "known_usd_micros": 0,
    }
    description_docs = {}
    if raw_descriptions is not None:
        descriptions = json.loads(raw_descriptions)
        description_docs = descriptions["documents"]
        if (descriptions["schema"] != DESCRIPTION_SCHEMA or not description_docs
                or description_docs.keys() - set(source[0]["document_ids"])):
            raise ValueError("Expected descriptions for existing documents")
        header |= {"schema": ENRICHMENT_EXPERIMENT, "description_sha256": hashlib.sha256(raw_descriptions).hexdigest()}
    yield header
    paired = iter(zip(source[1:], d2[1:], strict=True))
    for doc in corpus["documents"]:
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, question_hash = load_questions(corpus_path.parent / doc["questions"])
        manifest = {
            "type": "manifest", "document_id": snapshot.document_id, "snapshot_sha256": snapshot.sha256,
            "questions_sha256": question_hash, "case_ids": [row["id"] for row in questions],
        }
        manifests = next(paired, ())
        if snapshot.document_id != doc["id"] or not manifests or not all(_matches(row, manifest) for row in manifests):
            raise ValueError(f"Unexpected manifest for {doc['id']}")
        started = perf_counter_ns()
        ranker = ConceptRanker(snapshot)
        manifest["index_ms"] = (perf_counter_ns() - started) / 1_000_000
        rankers = {"packet": ranker, "catalog": ranker}
        if raw_descriptions is not None:
            supplement = description_docs.get(doc["id"])
            terms = {name: item["terms"] for name, item in supplement["concepts"].items()} if supplement else {}
            if supplement:
                fixture = json.loads((corpus_path.parent / doc["document"]).read_bytes())
                if supplement["snapshot_source_sha256"] != fixture["source"]["payload_sha256"]:
                    raise ValueError(f"Description provenance does not match {doc['id']}")
            started = perf_counter_ns()
            rankers["enriched"] = ConceptRanker(snapshot, terms)
            manifest["enriched_index_ms"] = (perf_counter_ns() - started) / 1_000_000
            manifest["description_basis"] = supplement["basis"] if supplement else None
            manifest["described_concepts"] = sorted(name for name, words in terms.items() if words)
        yield manifest
        for question in questions:
            before, frozen = next(paired)
            common = {"type": "case", "id": question["id"], "question": question["text"], "scope": frozen["scope"]}
            scope = parse_scope(frozen["scope"])
            eligible = scope.missing_fields() == ("concept",)
            if (not all(_matches(row, common) for row in (before, frozen)) or frozen["eligible"] != eligible
                    or before["entity_filter"] != scope.entity):
                raise ValueError(f"Unexpected case for {doc['id']}/{question['id']}")
            output = common | {"eligible": eligible, "arms": {}}
            if eligible:
                trace = before["retrieval"]["bge"]["trace"]
                citations = trace["citations"] if trace is not None else ()
                cells = [snapshot.resolve(_span(span)) for span in citations]
                if any(cell is None for cell in cells):
                    raise ValueError(f"Invalid packet provenance for {doc['id']}/{question['id']}")
                packet = {cell.scope.concept for cell in cells
                          if cell.scope.concept is not None and replace(cell.scope, concept=None) == scope}
                for arm, active in rankers.items():
                    started = perf_counter_ns()
                    ranking = active.rank(question["text"], scope, packet, catalog=arm != "packet")
                    lead = strong_lead(ranking)
                    elapsed = (perf_counter_ns() - started) / 1_000_000
                    output["arms"][arm] = {"leader": ranking[0].concept if lead else None,
                                           "ranking": [asdict(candidate) for candidate in ranking], "added_ms": elapsed}
            yield output
    if next(paired, None) is not None:
        raise ValueError("Unexpected entries after final document")


def conservative_rank[Label](scores: dict[Label, float], expected: Label) -> int | None:
    """Score ties at their last position to avoid credit from alphabetical order."""
    if expected not in scores:
        return None
    score = scores[expected]
    return sum(other >= score or isclose(other, score) for other in scores.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("d2", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--descriptions", type=Path)
    args = parser.parse_args()
    raw_descriptions = args.descriptions.read_bytes() if args.descriptions is not None else None
    for row in replay(args.source.read_bytes(), args.d2.read_bytes(), args.corpus, raw_descriptions=raw_descriptions):
        print(json.dumps(row))


if __name__ == "__main__":
    main()
