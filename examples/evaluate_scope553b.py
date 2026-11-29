"""Compare the forced READ packet with the frozen local search trace."""

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceSpan
from aegis.navigation import AgentStop
from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_routing_pairs import _rate
from examples.evaluate_scope553a import COHORTS, GROUP_OUTCOMES, evaluate_forced_retrieval
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus
from examples.run_scope553a import CONFIG
from examples.run_scope553b import EXPERIMENT, LIMITS, PLANNER, READ_BUDGET, WINDOW_RADIUS


_TOOLS = ["outline", "grep", "read_range"]


def _address(record: dict) -> CellAddress:
    return CellAddress(**record["address"])


def _validated_citations(records: list[dict], snapshot: DocumentSnapshot) -> set[CellAddress]:
    addresses = set()
    for record in records:
        address = _address(record)
        span = EvidenceSpan(record["document_id"], record["snapshot_sha256"], address, record["text"])
        if snapshot.resolve(span) is None or address in addresses:
            raise ValueError("Invalid or repeated READ citation")
        addresses.add(address)
    return addresses


def score_read(run: dict, snapshot: DocumentSnapshot, expected: set[CellAddress]) -> tuple[dict, set[CellAddress]]:
    history = run["history"]
    tools = [exchange["tool"] for exchange in history]
    if (tools != _TOOLS[:len(tools)] or not 0 <= run["tool_calls"] <= len(_TOOLS)
            or not 0 <= run["planner_calls"] <= LIMITS.calls or len(tools) > run["tool_calls"]
            or run["known_usd_micros"] != 0 or run["known_tokens"] != 0):
        raise ValueError("Unexpected READ tool sequence or usage")
    if run["stop"] == AgentStop.COMPLETE and (
        run["planner_calls"] != len(history) + 1 or run["tool_calls"] != len(history)
    ):
        raise ValueError("Completed READ sequence has inconsistent usage")

    located = {_address(item) for item in history[1]["result"]["locations"]} if "grep" in tools else set()
    read = _validated_citations(history[2]["result"]["citations"], snapshot) if "read_range" in tools else set()
    packet = run["packet"]
    packed = _validated_citations(packet["citations"], snapshot)
    seeds = {CellAddress(**address) for address in packet["seeds"]}
    if (len(seeds) != len(packet["seeds"]) or len(seeds) > CONFIG.seed_k
            or not packed <= seeds <= read or not 0 <= packet["tokens"] <= CONFIG.packet_tokens
            or (run["stop"] != AgentStop.COMPLETE and seeds)):
        raise ValueError("Invalid or unobserved READ evidence packet")
    outcome = run["stop"]
    if outcome == AgentStop.COMPLETE:
        if packed:
            outcome = "packet"
        elif read:
            outcome = "packet_empty"
        else:
            outcome = "read_empty" if "read_range" in tools else "grep_empty" if "grep" in tools else "no_anchor"
    return {
        "located_hit": bool(located & expected) if expected else None,
        "read_hit": bool(read & expected) if expected else None,
        "packet_hit": bool(packed & expected) if expected else None,
        "stop": run["stop"], "outcome": outcome, "pack_cells": len(packed), "packet_tokens": packet["tokens"],
        "read_cells": len(read), "elapsed_ms": run["elapsed_ms"],
        "tool_calls": run["tool_calls"], "planner_calls": run["planner_calls"],
    }, packed


def _local_citations(case: dict, mode: str) -> set[CellAddress]:
    arm = case["retrieval"][mode]
    return {_address(cite) for cite in arm["trace"]["citations"]} if arm["trace"] is not None else set()


def _summary(cases: list[dict]) -> dict:
    with_reference = [case for case in cases if case["read"]["packet_hit"] is not None]
    hits = {case["id"] for case in with_reference if case["read"]["packet_hit"]}
    local_hits = {
        mode: {case["id"] for case in with_reference if case["local_packet_hits"][mode]}
        for mode in ("bm25", "bge", "hybrid")
    }
    seen_locally = set.union(*local_hits.values())
    return {
        "cases": len(cases),
        "stage_hits": {stage: _rate(sum(case["read"][f"{stage}_hit"] for case in with_reference), len(with_reference))
                       for stage in ("located", "read", "packet")},
        "operational_failures": sum(case["read"]["stop"] != AgentStop.COMPLETE for case in cases),
        "outcomes": dict(Counter(case["read"]["outcome"] for case in cases)),
        "planner_calls": sum(case["read"]["planner_calls"] for case in cases),
        "tool_calls": sum(case["read"]["tool_calls"] for case in cases),
        "latency_ms": summarize_ms([case["read"]["elapsed_ms"] for case in cases]),
        "packet_comparison": {
            mode: {"gained": sorted(hits - existing), "lost": sorted(existing - hits),
                   "overlap": sorted(hits & existing)}
            for mode, existing in local_hits.items()
        },
        "gained_vs_all_local": sorted(hits - seen_locally),
        "still_missing_vs_all_local": sorted(
            case["id"] for case in with_reference if case["id"] not in hits | seen_locally
        ),
        "read_hit_outside_grep": sum(case["read"]["read_hit"] and not case["read"]["located_hit"]
                                    for case in with_reference),
        "read_hit_omitted_from_packet": sum(case["read"]["read_hit"] and not case["read"]["packet_hit"]
                                            for case in with_reference),
        "read_extra_cells_when_bge_and_read_hit": sum(
            case["additional_cells_vs_bge"] > 0 for case in with_reference
            if case["local_packet_hits"]["bge"] and case["read"]["packet_hit"]
        ),
    }


def evaluate_forced_read(records: list[dict], local: list[dict], corpus_path: Path, raw_gold: bytes, cohorts: dict) -> dict:
    baseline = evaluate_forced_retrieval(local, corpus_path, raw_gold, cohorts)
    checks = {
        "type": "collection", "schema": EXPERIMENT, "planner": PLANNER, "limits": asdict(LIMITS),
        "read_budget": asdict(READ_BUDGET), "radius": WINDOW_RADIUS,
        **{field: local[0][field] for field in ("corpus_sha256", "document_ids", "config", "encoder", "resolver")},
    }
    if (not records or len(records) != len(local) or any(records[0].get(k) != v for k, v in checks.items())):
        raise ValueError("READ trace must match the local baseline")
    corpus, _ = load_corpus(corpus_path)
    docs = {doc["id"]: doc for doc in corpus["documents"]}
    gold = json.loads(raw_gold)
    scored = iter(baseline["cases"])
    cases = []
    for row, prior in zip(records[1:], local[1:], strict=True):
        if prior["type"] == "manifest":
            document_id = prior["document_id"]
            keys = ("type", "document_id", "snapshot_sha256", "questions_sha256", "case_ids", "group")
            if any(row.get(key) != prior[key] for key in keys):
                raise ValueError(f"READ manifest differs from baseline for {document_id}")
            snapshot = load_snapshot(corpus_path.parent / docs[document_id]["document"])
            continue
        case = next(scored)
        if any(row.get(key) != prior[key] for key in ("type", "id", "question", "scope", "entity_filter")):
            raise ValueError(f"READ inputs differ from baseline for {case['id']}")
        expected = {CellAddress(*address) for address in gold[document_id][row["id"]].get("citations", ())}
        read, packet = score_read(row["read"], snapshot, expected)
        cases.append({
            "id": case["id"], "cohort": case["cohort"], "read": read,
            "local_packet_hits": {mode: arm["packet_hit"] for mode, arm in case["arms"].items()},
            "additional_cells_vs_bge": len(packet - _local_citations(prior, "bge")),
        })
    return {"manifest": records[0], "cases": cases, "all": _summary(cases),
            "cohorts": {name: _summary([case for case in cases if case["cohort"] == name])
                        for name in GROUP_OUTCOMES}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--local", type=Path, required=True, help="Frozen JSONL trace from 5.5.3 A")
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    parser.add_argument("--cohorts", type=Path, default=COHORTS)
    args = parser.parse_args()
    raw_trace, raw_local = args.trace.read_bytes(), args.local.read_bytes()
    report = evaluate_forced_read(
        [json.loads(line) for line in raw_trace.decode("utf-8-sig").splitlines()],
        [json.loads(line) for line in raw_local.decode("utf-8-sig").splitlines()],
        args.corpus, args.gold.read_bytes(), json.loads(args.cohorts.read_bytes()),
    )
    report["trace_sha256"] = hashlib.sha256(raw_trace).hexdigest()
    report["local_trace_sha256"] = hashlib.sha256(raw_local).hexdigest()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
