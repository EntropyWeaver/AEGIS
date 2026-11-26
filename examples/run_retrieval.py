"""Run retrieval and routing on document queries, and emit JSONL traces."""

import argparse
import hashlib
import json
import os
import platform
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import QuerySpec
from aegis.retrieval import RetrievalIndex, SearchConfig, SearchMode
from aegis.routing import Route
from examples.run_lookup import DEMO_BUDGET, DEMO_POLICY, FIXTURES, load_snapshot, parse_scope


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=[*SearchMode, "all"], default=SearchMode.BM25)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--offline", action="store_true", help="Use only cached BGE weights")
    parser.add_argument("--model-path", type=Path, help="Use a local model directory")
    parser.add_argument("--document", type=Path, default=FIXTURES / "retrieval_report.json")
    parser.add_argument("--queries", type=Path, default=FIXTURES / "retrieval_queries.json")
    parser.add_argument("--packet-tokens", type=int, default=SearchConfig().packet_tokens)
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.packet_tokens < 1:
        parser.error("--packet-tokens must be positive")

    modes = list(SearchMode) if args.mode == "all" else [SearchMode(args.mode)]
    snapshot = load_snapshot(args.document)
    query_bytes = args.queries.read_bytes()
    queries = json.loads(query_bytes)
    config = SearchConfig(packet_tokens=args.packet_tokens)

    encoder = None
    load_ms = None
    if modes != [SearchMode.BM25]:
        start = perf_counter_ns()
        encoder = BGEEncoder(
            device=args.device, local_files_only=args.offline, model_path=args.model_path,
        )
        load_ms = (perf_counter_ns() - start) / 1_000_000
    index = RetrievalIndex(snapshot, encoder, config=config)
    print(json.dumps({
        "type": "manifest",
        "document_id": snapshot.document_id,
        "snapshot_sha256": snapshot.sha256,
        "queries_sha256": hashlib.sha256(query_bytes).hexdigest(),
        "cells": len(snapshot.cells),
        "modes": modes,
        "repeats": args.repeats,
        "config": asdict(config),
        "policy_version": DEMO_POLICY.version,
        "tokenizer": index.tokenizer_id,
        "encoder": None if encoder is None else {
            "model": encoder.model_id,
            "revision": encoder.revision,
            "max_tokens": encoder.max_tokens,
            "device": args.device,
            "torch": version("torch"),
            "sentence_transformers": version("sentence-transformers"),
            "transformers": version("transformers"),
        },
        "setup_ms": {
            "model_load": load_ms, "fragments": index.fragment_build_ms,
            "bm25_index": index.bm25_build_ms, "bge_index": index.bge_build_ms,
        },
        "hardware": {
            "system": platform.system(), "machine": platform.machine(),
            "logical_cpus": os.cpu_count(), "python": platform.python_version(),
            "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
        },
        "api_cost_usd": 0,
    }))
    seen_modes = set()
    for repeat in range(1, args.repeats + 1):
        offset = (repeat - 1) % len(modes)
        for mode in modes[offset:] + modes[:offset]:
            for case in queries["cases"]:
                spec = QuerySpec(parse_scope(queries["query_defaults"] | case["scope"]))
                trace, result, lookup_ms = index.lookup(
                    case["text"], spec, mode, DEMO_BUDGET, DEMO_POLICY,
                )
                ran_retrieval = trace.packing_ms is not None
                first_search = ran_retrieval and mode not in seen_modes
                if ran_retrieval:
                    seen_modes.add(mode)
                plan = result.gate.plan if result.decision.route is Route.GENERATE else None
                print(json.dumps({
                    "type": "lookup", "id": case["id"], "mode": mode, "repeat": repeat,
                    "first_search": first_search,
                    "query": case["text"], "query_scope": asdict(spec.scope), "search": asdict(trace),
                    "gate_and_route_ms": lookup_ms, "gate": result.gate.status,
                    "evidence_reasons": result.gate.reasons, "decision": asdict(result.decision),
                    "authorized_value": str(plan.value) if plan else None,
                }))


if __name__ == "__main__":
    main()
