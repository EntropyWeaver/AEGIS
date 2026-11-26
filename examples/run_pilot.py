"""Run a capped, auditable OpenAI planner comparison over public data."""

import argparse
import hashlib
import json
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from langsmith import tracing_context

from aegis.bge import BGEEncoder
from aegis.billing import Ledger, Price
from aegis.evidence import QuerySpec
from aegis.navigation import AgentLimits
from aegis.openai_planner import OpenAIPlanner
from aegis.retrieval import RetrievalIndex, SearchConfig
from aegis.routing import Resources, RoutingPolicy
from aegis.workflow import Request, SystemMode, Workflow
from examples.run_lookup import FIXTURES, load_snapshot, parse_scope
from examples.run_workflow import describe_run


CAP_MICROS = 500_000
LIMITS = AgentLimits(calls=4)
POLICY = RoutingPolicy(Resources(80_000, 8224, 10_008), Resources(1000, 0, 0), "pilot-v1")
BUDGET = Resources(90_000, 8224, 10_008)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--offline-encoder", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Show the matrix without contacting OpenAI")
    args = parser.parse_args()
    if args.ledger.resolve() == args.output.resolve():
        parser.error("The ledger and output paths must differ")

    if args.smoke:
        report_path = FIXTURES / "retrieval_report.json"
        query_path = FIXTURES / "workflow_queries.json"
        modes = [SystemMode.AEGIS]
        config = SearchConfig(seed_k=1)
    else:
        report_path = FIXTURES / "treasury_pilot_report.json"
        query_path = FIXTURES / "treasury_pilot_queries.json"
        modes = list(SystemMode)
        config = SearchConfig()
    if args.output.exists() and not args.dry_run:
        parser.error("Output already exists")
    raw_queries = query_path.read_bytes()
    queries = json.loads(raw_queries)
    cases = [case for case in queries["cases"] if not args.smoke or case["id"] in {"direct", "rescue"}]
    snapshot = load_snapshot(report_path)
    manifest = {
        "type": "manifest", "stage": "smoke" if args.smoke else "pilot",
        "document_id": snapshot.document_id, "snapshot_sha256": snapshot.sha256,
        "queries_sha256": hashlib.sha256(raw_queries).hexdigest(),
        "modes": modes, "cases": [case["id"] for case in cases],
        "config": asdict(config), "policy": asdict(POLICY), "budget": asdict(BUDGET),
        "agent_limits": asdict(LIMITS), "price": asdict(Price()), "cap_micros": CAP_MICROS,
    }
    if args.dry_run:
        print(json.dumps(manifest, indent=2))
        return

    ledger = Ledger(args.ledger, CAP_MICROS, Price())
    begin = perf_counter()
    encoder = BGEEncoder(local_files_only=args.offline_encoder)
    loaded = perf_counter()
    index = RetrievalIndex(snapshot, encoder, config=config)
    planner = OpenAIPlanner(ledger)
    workflow = Workflow(index, POLICY, planner=planner, limits=LIMITS)
    manifest.update({
        "encoder": encoder.tokenizer_id, "encoder_load_ms": (loaded - begin) * 1000,
        "bm25_build_ms": index.bm25_build_ms, "bge_build_ms": index.bge_build_ms,
        "langgraph": version("langgraph"), "langchain_openai": version("langchain-openai"),
        "opening_ledger": ledger.totals(),
    })
    try:
        with args.output.open("x", encoding="utf-8", buffering=1) as stream, tracing_context(enabled=False):
            print(json.dumps(manifest), file=stream)
            for index_in_run, case in enumerate(cases):
                spec = QuerySpec(parse_scope(queries["query_defaults"] | case["scope"]))
                offset = index_in_run % len(modes)
                for mode in modes[offset:] + modes[:offset]:
                    request = Request(case["text"], spec, mode, BUDGET)
                    planner.label = f"{manifest['stage']}/{case['id']}/{mode}"
                    start = len(planner.events)
                    result = workflow.run(request)
                    row = describe_run(case["id"], request, result)
                    row["calls"] = [asdict(event) for event in planner.events[start:]]
                    print(json.dumps(row), file=stream)
            print(json.dumps({"type": "ledger", **ledger.totals()}), file=stream)
    finally:
        planner.close()


if __name__ == "__main__":
    main()
