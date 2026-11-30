"""Compare flat and section-first ranking over the same document labels."""

import argparse
import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from math import isclose
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope
from aegis.retrieval import BM25Index, DenseIndex, Encoder, Fragment
from examples.evaluate_scope553d1 import _decode
from examples.run_concept_hypothesis_a import LEAD_RATIO, MIN_LEAD_TERMS, _matches
from examples.run_lookup import load_snapshot, parse_scope
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope553d1 import _terms
from examples.run_scope553d2 import EXPERIMENT as D2_SCHEMA


EXPERIMENT = "aegis-section-concept-ranking-v1"
DENSE_EXPERIMENT = "aegis-section-concept-bge-v1"
SECTION_CUT = 3


@dataclass(frozen=True)
class PairHit:
    section: str
    concept: str
    score: float
    shared_terms: tuple[str, ...]


class SectionIndex:
    """Two views over one set of compatible section and concept labels."""

    def __init__(self, scopes: set[LookupScope]) -> None:
        pairs = sorted({(scope.section, scope.concept) for scope in scopes
                        if scope.section is not None and scope.concept is not None})
        self.pairs = {CellAddress(1, index, 1): pair for index, pair in enumerate(pairs, 1)}
        self.words = {address: _terms(section) | _terms(concept)
                      for address, (section, concept) in self.pairs.items()}
        self.pair_index = BM25Index([
            Fragment(address, None, " ".join(sorted(words))) for address, words in self.words.items()
        ])
        by_section: dict[str, set[str]] = defaultdict(set)
        for address, (section, _) in self.pairs.items():
            by_section[section].update(self.words[address])
        self.sections = {CellAddress(1, index, 1): section for index, section in enumerate(sorted(by_section), 1)}
        self.section_index = BM25Index([
            Fragment(address, None, " ".join(sorted(by_section[section])))
            for address, section in self.sections.items()
        ])

    def build_dense(self, encoder: Encoder) -> DenseIndex:
        fragments = [Fragment(address, None, f"Section: {section}. Concept: {concept}.")
                     for address, (section, concept) in self.pairs.items()]
        index = DenseIndex(fragments, encoder)
        if index.exclusions:
            raise ValueError("BGE excluded pairs from the fixed comparison")
        return index

    def rank_dense(
        self, query: str, terms: set[str], index: DenseIndex, *, shortlist: set[str] | None = None,
    ) -> dict:
        allowed = {address for address, (section, _) in self.pairs.items()
                   if shortlist is None or section in shortlist}
        hits = index.search(query, allowed, len(allowed))
        if len(hits) != len(allowed):
            raise ValueError("BGE did not rank the complete requested set")
        sections = {}
        ranking = []
        for hit in hits:
            section, concept = self.pairs[hit.address]
            sections.setdefault(section, hit.score)
            ranking.append(PairHit(section, concept, hit.score, tuple(sorted(terms & self.words[hit.address]))))
        return {
            "sections": sections, "eligible_pairs": len(allowed), "ranking": [asdict(hit) for hit in ranking],
            "top2_gap": ranking[0].score - ranking[1].score if len(ranking) >= 2 else None,
        }

    def shortlist(self, query: str) -> tuple[dict[str, float], set[str]]:
        hits = self.section_index.search(query, set(self.sections), len(self.sections))
        sections = {self.sections[hit.address]: hit.score for hit in hits}
        if not hits:
            return sections, set()
        cutoff = hits[min(SECTION_CUT, len(hits)) - 1].score
        return sections, {section for section, score in sections.items() if score >= cutoff or isclose(score, cutoff)}

    def rank(self, terms: set[str], *, hierarchical: bool) -> dict:
        query = " ".join(sorted(terms))
        candidates = set(self.pairs)
        shortlisted = {section for section, _ in self.pairs.values()}
        if hierarchical:
            sections, shortlisted = self.shortlist(query)
            candidates = {address for address, (section, _) in self.pairs.items() if section in shortlisted}
        ranking = []
        for hit in self.pair_index.search(query, candidates, len(candidates)):
            section, concept = self.pairs[hit.address]
            ranking.append(PairHit(section, concept, hit.score, tuple(sorted(terms & self.words[hit.address]))))
        if not hierarchical:
            sections = {}
            for hit in ranking:
                sections.setdefault(hit.section, hit.score)
        lead = ranking and len(ranking[0].shared_terms) >= MIN_LEAD_TERMS and (
            len(ranking) == 1 or ranking[0].score >= LEAD_RATIO * ranking[1].score
        )
        return {
            "sections": sections, "shortlisted_sections": sorted(shortlisted), "eligible_pairs": len(candidates),
            "ranking": [asdict(hit) for hit in ranking],
            "leader": asdict(ranking[0]) if lead else None,
        }


def _compatible(snapshot: DocumentSnapshot) -> dict[LookupScope, set[LookupScope]]:
    groups: dict[LookupScope, set[LookupScope]] = defaultdict(set)
    for cell in snapshot.cells:
        if not cell.scope.missing_fields():
            groups[replace(cell.scope, concept=None, section=None)].add(cell.scope)
    return groups


def replay(raw_d2: bytes, corpus_path: Path, *, encoder: Encoder | None = None):
    frozen = _decode(raw_d2)
    corpus, digest = load_corpus(corpus_path)
    if not frozen or not _matches(frozen[0], {"schema": D2_SCHEMA, "corpus_sha256": digest}):
        raise ValueError("Expected the frozen D.2 inputs")
    header = {
        "type": "collection", "schema": EXPERIMENT, "corpus_sha256": digest,
        "d2_sha256": hashlib.sha256(raw_d2).hexdigest(), "section_cut": SECTION_CUT,
        "min_lead_terms": MIN_LEAD_TERMS, "lead_ratio": LEAD_RATIO,
        "api_calls": 0, "known_usd_micros": 0,
    }
    if encoder is not None:
        if encoder.tokenizer_id != frozen[0]["encoder"]:
            raise ValueError("BGE must match the encoder revision recorded in D.2")
        header |= {"schema": DENSE_EXPERIMENT, "encoder": encoder.tokenizer_id}
    yield header
    rows = iter(frozen[1:])
    for doc in corpus["documents"]:
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, question_hash = load_questions(corpus_path.parent / doc["questions"])
        manifest = {
            "type": "manifest", "document_id": doc["id"], "snapshot_sha256": snapshot.sha256,
            "questions_sha256": question_hash, "case_ids": [question["id"] for question in questions],
        }
        if snapshot.document_id != doc["id"] or not _matches(next(rows, {}), manifest):
            raise ValueError(f"Unexpected manifest for {doc['id']}")
        groups = _compatible(snapshot)
        indexes: dict[LookupScope, SectionIndex] = {}
        dense_indexes: dict[LookupScope, DenseIndex] = {}
        yield manifest
        for question in questions:
            prior = next(rows, {})
            key = {"type": "case", "id": question["id"], "question": question["text"]}
            if not _matches(prior, key):
                raise ValueError(f"Unexpected question for {doc['id']}")
            scope = parse_scope(prior["scope"])
            eligible = set(scope.missing_fields()) == {"concept", "section"}
            record = key | {"scope": prior["scope"], "eligible": eligible, "arms": {}, "index_ms": None}
            if eligible:
                if scope not in indexes:
                    start = perf_counter_ns()
                    indexes[scope] = SectionIndex(groups.get(scope, set()))
                    record["index_ms"] = (perf_counter_ns() - start) / 1_000_000
                if encoder is not None and scope not in dense_indexes:
                    start = perf_counter_ns()
                    dense_indexes[scope] = indexes[scope].build_dense(encoder)
                    record["bge_index_ms"] = (perf_counter_ns() - start) / 1_000_000
                known = set().union(*(_terms(value) for value in prior["scope"].values() if value is not None))
                terms = _terms(question["text"]) - known
                index = indexes[scope]
                start = perf_counter_ns()
                flat = index.rank(terms, hierarchical=False)
                record["arms"]["flat"] = flat | {"ranking_ms": (perf_counter_ns() - start) / 1_000_000}
                start = perf_counter_ns()
                if encoder is None:
                    arm, ranked = "hierarchical", index.rank(terms, hierarchical=True)
                else:
                    arm, ranked = "bge", index.rank_dense(question["text"], terms, dense_indexes[scope])
                record["arms"][arm] = ranked | {"ranking_ms": (perf_counter_ns() - start) / 1_000_000}
            yield record
    if next(rows, None) is not None:
        raise ValueError("Unexpected trailing rows in D.2")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("d2", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--bge", action="store_true", help="Compare local BGE with the flat arm")
    parser.add_argument("--offline-encoder", action="store_true", help="Use only cached BGE model files")
    args = parser.parse_args()
    start = perf_counter_ns()
    encoder = BGEEncoder(local_files_only=args.offline_encoder) if args.bge else None
    model_load_ms = (perf_counter_ns() - start) / 1_000_000
    for row in replay(args.d2.read_bytes(), args.corpus, encoder=encoder):
        if row["type"] == "collection" and encoder is not None:
            row["model_load_ms"] = model_load_ms
        print(json.dumps(row))


if __name__ == "__main__":
    main()
