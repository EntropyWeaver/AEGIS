"""Recompute pre-READ signals and compare paired routing policies."""

import argparse
import gzip
import hashlib
import json
import math
import statistics
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from aegis.bge import BGEEncoder
from aegis.retrieval import RetrievalIndex, SearchMode, _tokens
from aegis.scope_resolution import ScopeResolver
from examples.run_read_ablation5 import CONFIG, WEIGHTS_SHA256, sha
from examples.run_read_bank import frozen_bank, make_snapshot

SPEC = {
    "development": ("read-bank", "development"),
    "sealed": ("read-bank", "sealed"),
    "real": ("read-real", "real"),
    "stress": ("read-real", "stress"),
}
BINS = {
    "branch_distance": (0.25, 0.5, 0.75),
    "lexical_coverage": (0.25, 0.5, 0.75),
    "rrf_margin": (0.001, 0.005),
    "rrf_entropy": (0.25, 0.5, 0.75),
    "bge_top": (0.5, 0.7, 0.85),
}


def entries(path):
    raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return [json.loads(line) for line in raw.splitlines()]


def key(item):
    return item["family"] + "/" + item["id"]


def band(value, boundaries):
    if value is None:
        return "missing"
    for i, boundary in enumerate(boundaries):
        if value < boundary:
            return f"<{boundary}" if not i else f"[{boundaries[i-1]},{boundary})"
    return f">={boundaries[-1]}"


def rates(rows):
    failures = sum(not r["cheap_correct"] for r in rows)
    successes = sum(r["cheap_correct"] for r in rows)
    result = {
        "n": len(rows), "cheap_failures": failures, "cheap_successes": successes,
        "rescues": sum(r["rescued"] for r in rows), "harms": sum(r["harmed"] for r in rows),
        "rescues_per_cheap_failure": sum(r["rescued"] for r in rows) / failures if failures else None,
        "harms_per_cheap_success": sum(r["harmed"] for r in rows) / successes if successes else None,
        "new_wrong_answers": sum(r["new_wrong"] for r in rows),
        "net_correct_delta": sum(r["delta"] for r in rows),
        "read_ms": round(sum(r["read_ms"] for r in rows), 4),
        "incremental_ms": round(sum(r["incremental_ms"] for r in rows), 4),
        "planner_calls": sum(r["planner_calls"] for r in rows),
        "tool_calls": sum(r["tool_calls"] for r in rows),
        "model_tokens": sum(r["model_tokens"] for r in rows),
        "known_usd_micros": sum(r["known_usd_micros"] for r in rows),
    }
    return result


def signals(index, question, scope):
    trace = index.search(question, SearchMode.HYBRID, entity=scope.entity)
    bm25, bge, fused = trace.bm25, trace.bge, trace.fused
    bm_set, bge_set = ({item.address for item in branch[:8]} for branch in (bm25, bge))
    union = bm_set | bge_set
    distance = 1 - len(bm_set & bge_set) / len(union) if union else None
    terms = set(_tokens(question))
    top_words = set(_tokens(index._fragments[fused[0].address].text)) if fused else set()
    coverage = len(terms & top_words) / len(terms) if terms and fused else None
    margin = fused[0].score - fused[1].score if len(fused) >= 2 else None
    weights = [hit.score for hit in fused if hit.score > 0]
    total = sum(weights)
    entropy = (-sum((x / total) * math.log(x / total) for x in weights) / math.log(len(weights))
               if len(weights) > 1 else None)
    return {
        "reason": None,
        "branch_distance": distance, "lexical_coverage": coverage, "rrf_margin": margin,
        "rrf_entropy": entropy, "bge_top": bge[0].score if bge else None,
        "top_rrf": fused[0].score if fused else None,
        "bm25_top8": [asdict(item) for item in bm25[:8]],
        "bge_top8": [asdict(item) for item in bge[:8]],
        "rrf_all": [asdict(item) for item in fused],
    }, trace


def analyze(name, data_dir, encoder):
    bank_name, split = SPEC[name]
    bank_dir = Path("examples/fixtures") / bank_name
    _, bank_path, bank = frozen_bank(split, bank_dir)
    directory = data_dir / name
    raw_path, scored_path = directory / "replay.jsonl.gz", directory / "cases.jsonl.gz"
    scored = {row["id"]: row for row in entries(scored_path)}
    raw_rows = entries(raw_path)
    header = raw_rows.pop(0)
    if header["input_sha256"] != sha(bank_path) or header["weights_sha256"] != WEIGHTS_SHA256:
        raise ValueError(f"{name}: replay inputs differ")
    traces = {key(row): row for row in raw_rows}
    if set(scored) != set(traces) or len(scored) != len(raw_rows):
        raise ValueError(f"{name}: mismatched paired cases")
    output = []
    for doc in bank["documents"]:
        snapshot = make_snapshot(doc)
        resolver = ScopeResolver(snapshot)
        index = RetrievalIndex(snapshot, encoder, config=CONFIG)
        for question in doc["cases"]:
            ident = doc["family"] + "/" + question["id"]
            original = traces[ident]
            result = scored[ident]
            scope = resolver.resolve(question["text"]).spec.scope
            if (asdict(scope) != original["arms"]["hybrid"]["scope"]
                    or original["snapshot_sha256"] != snapshot.sha256):
                raise ValueError(f"{ident}: scope or snapshot mismatch")
            sig, trace = signals(index, question["text"], scope)
            original_stage = original["arms"]["hybrid"]["stages"]["hybrid"]
            if ([asdict(x) for x in trace.seeds] != original_stage["seeds"]
                    or [asdict(x.address) for x in trace.citations] != original["arms"]["hybrid"]["packet"]["citations"]):
                raise ValueError(f"{ident}: search differs from the paired replay")
            sig["reason"] = original["arms"]["hybrid"]["reason"]
            cheap, escalated = (result["arms"][arm] for arm in ("hybrid", "hybrid_read"))
            nav = original["arms"]["hybrid_read"]["stages"]["navigation"]
            output.append({
                "id": ident, "family": doc["family"], "signal": sig,
                "rule_eligible": sig["reason"] == "recoverable_evidence_gap" and not scope.missing_fields(),
                "cheap_correct": bool(result["cheap_correct"]), "escalated_correct": bool(result["escalated_correct"]),
                "rescued": bool(result["rescued"]), "harmed": bool(result["harmed"]),
                "delta": int(result["escalated_correct"]) - int(result["cheap_correct"]),
                "new_wrong": escalated["outcome"] == "answer" and not escalated["correct"]
                    and (cheap["outcome"] != "answer" or cheap["correct"]),
                "incremental_ms": result["incremental_ms"], "read_ms": result["read_ms"],
                "planner_calls": nav["planner_calls"], "tool_calls": nav["tool_calls"],
                "model_tokens": nav["known_tokens"], "known_usd_micros": nav["known_usd_micros"],
            })
    if len(output) != len(scored):
        raise ValueError(f"{name}: unexpected case count")
    return output


def curve(rows):
    ordered = sorted((r for r in rows if r["rule_eligible"]),
                     key=lambda r: hashlib.sha256(("aegis-router3-v1/" + r["id"]).encode()).digest())
    oracle = sorted(rows, key=lambda r: (-r["delta"], r["id"]))
    n = len(rows)
    points = []
    for cap in range(len(ordered) + 1):
        chosen = ordered[:cap]
        oracle_chosen = oracle[:cap]
        points.append({
            "budget": cap, "fraction": cap / n if n else 0,
            "rule": rates(chosen),
            "random": {field: sum(r[field] for r in rows) * cap / n if n else 0
                       for field in ("rescued", "harmed", "delta", "new_wrong", "read_ms",
                                     "incremental_ms", "planner_calls", "tool_calls", "model_tokens", "known_usd_micros")},
            "oracle": rates(oracle_chosen),
        })
    return points


def aggregate(rows):
    bands = {}
    for feature, boundaries in BINS.items():
        labels = sorted({band(row["signal"][feature], boundaries) for row in rows})
        bands[feature] = {label: rates([r for r in rows if band(r["signal"][feature], boundaries) == label])
                          for label in labels}
    reasons = sorted({row["signal"]["reason"] for row in rows})
    groups = {"all": rows} | {family: [r for r in rows if r["family"] == family]
                              for family in sorted({row["family"] for row in rows})}
    return {
        "all": rates(rows),
        "reasons": {reason: rates([r for r in rows if r["signal"]["reason"] == reason]) for reason in reasons},
        "bands": bands,
        "curves": {group: curve(items) for group, items in groups.items()},
        "eligible_ids": [r["id"] for r in rows if r["rule_eligible"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", required=True, type=Path)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if sha(args.model_path / "model.safetensors") != WEIGHTS_SHA256:
        raise ValueError("Expected the pinned BGE weights")
    args.out.mkdir(parents=True, exist_ok=True)
    encoder = BGEEncoder(local_files_only=True, model_path=args.model_path)
    result = {}
    for dataset in SPEC:
        print(f"Analysing {dataset}", flush=True)
        rows = analyze(dataset, args.data_dir, encoder)
        (args.out / f"{dataset}.jsonl").write_text("".join(
            json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows))
        result[dataset] = aggregate(rows)
    (args.out / "summary.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
