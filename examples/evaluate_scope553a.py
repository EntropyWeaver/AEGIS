"""Score rank and packed citations separately on frozen development cohorts."""

import argparse
import hashlib
import json
from dataclasses import asdict
from itertools import groupby
from pathlib import Path

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceSpan
from aegis.retrieval import SearchMode
from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_routing_pairs import _rate
from examples.run_lookup import FIXTURES, load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope553a import CONFIG, EXPERIMENT, MODES


COHORTS = FIXTURES / "scope553a-cohorts.json"
GROUP_OUTCOMES = {
    "missed_answers": "answer", "correct_answers": "answer",
    "expected_abstention": "abstain", "expected_clarification": "clarify",
}
RANK_FIELD = {SearchMode.BM25: "bm25", SearchMode.BGE: "bge", SearchMode.HYBRID: "fused"}


def score_retrieval(run: dict, mode: SearchMode, snapshot: DocumentSnapshot,
                    expected: set[CellAddress]) -> dict:
    elapsed = run["elapsed_ms"]
    if run["error"] is not None:
        if run["trace"] is not None:
            raise ValueError("Failed retrieval must have no trace")
        return {"error": run["error"], "elapsed_ms": elapsed, "rank": None,
                "packet_hit": False if expected else None, "packet_tokens": None, "packet_cells": None}
    trace = run["trace"]
    order = [CellAddress(**item["address"]) for item in trace[RANK_FIELD[mode]]]
    seeds = [CellAddress(**address) for address in trace["seeds"]]
    if seeds != order[:CONFIG.seed_k] or len(set(order)) != len(order):
        raise ValueError("Rank and packet seeds are inconsistent")
    spans = [
        EvidenceSpan(item["document_id"], item["snapshot_sha256"],
                     CellAddress(**item["address"]), item["text"])
        for item in trace["citations"]
    ]
    if (not 0 <= trace["packet_tokens"] <= CONFIG.packet_tokens
            or len({span.address for span in spans}) != len(spans)
            or any(span.address not in seeds or snapshot.resolve(span) is None for span in spans)):
        raise ValueError("Invalid evidence packet")
    return {
        "error": None, "elapsed_ms": elapsed,
        "rank": next((i for i, address in enumerate(order, 1) if address in expected), None),
        "packet_hit": any(span.address in expected for span in spans) if expected else None,
        "packet_tokens": trace["packet_tokens"], "packet_cells": len(spans),
    }


def _summary(cases: list[dict]) -> dict:
    per_mode = {}
    for mode in MODES:
        observations = [case["arms"][mode] for case in cases]
        answerable = [arm for arm in observations if arm["packet_hit"] is not None]
        successful = [arm for arm in observations if arm["error"] is None]
        per_mode[mode] = {
            "attempted": len(observations),
            "operational_failures": len(observations) - len(successful),
            "rank_hits": {f"top{k}": _rate(sum(
                arm["rank"] is not None and arm["rank"] <= k for arm in answerable
            ), len(answerable)) for k in (1, 3, 5, 8, 16)},
            "packet_hits": _rate(sum(arm["packet_hit"] for arm in answerable), len(answerable)),
            "top8_hits_omitted_from_packet": sum(
                arm["rank"] is not None and arm["rank"] <= CONFIG.seed_k and not arm["packet_hit"]
                for arm in answerable
            ),
            "mean_packet_tokens": sum(arm["packet_tokens"] for arm in successful) / len(successful)
            if successful else None,
            "latency_ms": summarize_ms([arm["elapsed_ms"] for arm in observations]),
        }
    hits = {
        mode: {case["id"] for case in cases if case["arms"][mode]["packet_hit"] is True}
        for mode in MODES
    }
    hybrid = hits[SearchMode.HYBRID]
    lexical, dense = hits[SearchMode.BM25], hits[SearchMode.BGE]
    return {
        "cases": len(cases), "by_mode": per_mode,
        "packet_changes_vs_hybrid": {
            mode: {"gained": sorted(hits[mode] - hybrid), "lost": sorted(hybrid - hits[mode]),
                   "overlap": sorted(hits[mode] & hybrid)}
            for mode in (SearchMode.BM25, SearchMode.BGE)
        },
        "bm25_bge_packet_overlap": {
            "both": sorted(lexical & dense), "bm25_only": sorted(lexical - dense),
            "bge_only": sorted(dense - lexical), "union": len(lexical | dense),
        },
    }


def evaluate_forced_retrieval(records: list[dict], corpus_path: Path, raw_gold: bytes, cohorts: dict) -> dict:
    corpus, digest = load_corpus(corpus_path)
    doc_ids = [doc["id"] for doc in corpus["documents"]]
    gold = json.loads(raw_gold)
    if (cohorts["schema"] != "aegis-retrieval-cohorts-v1" or cohorts["corpus_sha256"] != digest
            or cohorts["gold_sha256"] != hashlib.sha256(raw_gold).hexdigest() or set(gold) != set(doc_ids)):
        raise ValueError("Expected the frozen corpus and references")
    if set(cohorts["groups"]) != set(GROUP_OUTCOMES):
        raise ValueError("Unexpected cohorts")
    group_by_case = {case: name for name, ids in cohorts["groups"].items() for case in ids}
    if len(group_by_case) != sum(map(len, cohorts["groups"].values())):
        raise ValueError("Duplicate case across cohorts")
    if not records:
        raise ValueError("Expected a collection trace")
    header, *rows = records
    checks = {"type": "collection", "schema": EXPERIMENT, "corpus_sha256": digest,
              "document_ids": doc_ids, "modes": list(MODES), "config": asdict(CONFIG),
              "planner_calls": 0, "known_usd_micros": 0}
    if any(header.get(key) != value for key, value in checks.items()):
        raise ValueError("Unexpected experiment manifest")
    groups = iter(groupby(rows, key=lambda row: row["type"] == "manifest"))
    cases = []
    for doc in corpus["documents"]:
        doc_id = doc["id"]
        is_manifest, group = next(groups, (False, ()))
        manifests = list(group)
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, questions_hash = load_questions(corpus_path.parent / doc["questions"])
        ids = [q["id"] for q in questions]
        expected_manifest = {"document_id": doc_id, "snapshot_sha256": snapshot.sha256,
                             "questions_sha256": questions_hash, "case_ids": ids, "group": doc["group"]}
        if (not is_manifest or len(manifests) != 1 or snapshot.document_id != doc_id
                or any(manifests[0].get(k) != v for k, v in expected_manifest.items())):
            raise ValueError(f"Unexpected manifest for {doc_id}")
        is_manifest, group = next(groups, (True, ()))
        observed = list(group)
        if is_manifest or [row["id"] for row in observed] != ids or set(gold[doc_id]) != set(ids):
            raise ValueError(f"Missing or unexpected questions for {doc_id}")
        for row, question in zip(observed, questions, strict=True):
            case_id = f"{doc_id}/{row['id']}"
            cohort = group_by_case.get(case_id)
            label = gold[doc_id][row["id"]]
            if (row["type"] != "case" or row["question"] != question["text"]
                    or row["entity_filter"] != row["scope"]["entity"] or row["retrieval"].keys() != set(MODES)
                    or cohort is None or label["outcome"] != GROUP_OUTCOMES[cohort]):
                raise ValueError(f"Unexpected retrieval record for {case_id}")
            expected = {CellAddress(*address) for address in label.get("citations", ())}
            if bool(expected) != (label["outcome"] == "answer"):
                raise ValueError(f"Unexpected citation reference for {case_id}")
            cases.append({
                "id": case_id, "cohort": cohort, "entity_filter": row["entity_filter"],
                "arms": {mode: score_retrieval(row["retrieval"][mode], mode, snapshot, expected) for mode in MODES},
            })
    if next(groups, None) is not None or len(cases) != len(group_by_case):
        raise ValueError("Unexpected records or cohort members after the last document")
    return {"manifest": header, "cases": cases,
            "all": _summary(cases),
            "cohorts": {name: _summary([case for case in cases if case["cohort"] == name])
                        for name in GROUP_OUTCOMES}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    parser.add_argument("--cohorts", type=Path, default=COHORTS)
    args = parser.parse_args()
    records = [json.loads(line) for line in args.trace.read_text(encoding="utf-8-sig").splitlines()]
    print(json.dumps(evaluate_forced_retrieval(
        records, args.corpus, args.gold.read_bytes(), json.loads(args.cohorts.read_bytes()),
    ), indent=2))


if __name__ == "__main__":
    main()
