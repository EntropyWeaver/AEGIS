"""Observe hybrid and hybrid-plus-READ from the same search without paid calls."""

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from aegis.bge import BGEEncoder
from aegis.evidence import QuerySpec
from aegis.retrieval import RetrievalIndex, SearchConfig
from aegis.routing import Resources
from aegis.workflow import Request, SystemMode, Workflow
from examples.run_lookup import DEMO_POLICY, FIXTURES, load_snapshot, parse_scope
from examples.run_workflow import WORKFLOW_BUDGET, FixtureEncoder, describe_run, fixture_planner


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", type=Path, default=FIXTURES / "routing_pairs_report.json")
    parser.add_argument("--queries", type=Path, default=FIXTURES / "routing_pairs_queries.json")
    parser.add_argument("--encoder", choices=("fixture", "bge"), default="fixture")
    parser.add_argument("--offline-encoder", action="store_true")
    parser.add_argument("--seed-k", type=int, default=1)
    parser.add_argument("--expanded-seed-k", type=int, default=16)
    parser.add_argument("--expansion", action="store_true", help="Compare the four expansion policies")
    parser.add_argument("--comparators", action="store_true", help="Also run standalone READ and agentic RAG")
    args = parser.parse_args()
    config = SearchConfig(seed_k=args.seed_k)
    if not config.seed_k < args.expanded_seed_k <= config.candidate_k:
        parser.error("Expected seed-k < expanded-seed-k <= candidate-k")
    snapshot = load_snapshot(args.document)
    raw = args.queries.read_bytes()
    queries = json.loads(raw)
    case_ids = [case["id"] for case in queries["cases"]]
    if not case_ids or len(case_ids) != len(set(case_ids)):
        parser.error("Expected nonempty unique query IDs")
    encoder = BGEEncoder(local_files_only=args.offline_encoder) if args.encoder == "bge" else FixtureEncoder()
    index = RetrievalIndex(snapshot, encoder, config=config)
    workflow = Workflow(index, DEMO_POLICY, planner=fixture_planner)
    comparators = [SystemMode.READ, SystemMode.AGENTIC_RAG] if args.comparators else []
    print(json.dumps({
        "type": "manifest",
        "schema": "aegis-expansion-v1" if args.expansion else "aegis-routing-pairs-v1",
        "document_id": snapshot.document_id, "snapshot_sha256": snapshot.sha256,
        "queries_sha256": hashlib.sha256(raw).hexdigest(), "cases": case_ids,
        "config": asdict(config), "expanded_seed_k": args.expanded_seed_k,
        "encoder": index.tokenizer_id, "planner": "fixture-v1", "comparators": comparators,
        "expansion_policy": "recoverable-gap-v1" if args.expansion else None,
        "policy": asdict(DEMO_POLICY), "budget": asdict(WORKFLOW_BUDGET),
    }))
    for case in queries["cases"]:
        spec = QuerySpec(parse_scope(queries["query_defaults"] | case["scope"]))
        budget = Resources(*case["budget"]) if "budget" in case else WORKFLOW_BUDGET
        request = Request(case["text"], spec, SystemMode.AEGIS, budget)

        def describe(run, mode, *, include_hybrid=False):
            if run is None:
                return None
            row = describe_run(case["id"], Request(case["text"], spec, mode, budget), run)
            if not include_hybrid:
                row.pop("hybrid")
            return row

        if args.expansion:
            result = workflow.compare_expansion(request, expanded_seed_k=args.expanded_seed_k)
            print(json.dumps({
                "type": "expansion", "id": case["id"], "budget": asdict(budget),
                "narrow": describe(result.narrow, SystemMode.HYBRID, include_hybrid=True),
                "wide_fixed": describe(result.wide_fixed, SystemMode.HYBRID, include_hybrid=True),
                "narrow_read": describe(result.narrow_read, SystemMode.AEGIS),
                "expand_local": describe(result.expand_local, SystemMode.HYBRID),
                "expand_read": describe(result.expand_read, SystemMode.AEGIS),
                "expanded": result.expanded,
                "comparators": {
                    mode: describe(workflow.run(Request(case["text"], spec, mode, budget)), mode)
                    for mode in comparators
                },
            }))
            continue

        pair = workflow.compare(request, expanded_seed_k=args.expanded_seed_k)
        print(json.dumps({
            "type": "pair", "id": case["id"], "budget": asdict(budget),
            "hybrid": describe(pair.hybrid, SystemMode.HYBRID, include_hybrid=True),
            "expanded": describe(pair.expanded, SystemMode.HYBRID, include_hybrid=True),
            "with_read": describe(pair.with_read, SystemMode.AEGIS),
            "read_unobserved": pair.read_unobserved,
            "adaptive": describe(pair.adaptive, SystemMode.AEGIS),
            "adaptive_route": "read" if pair.adaptive is pair.with_read else "hybrid",
            "comparators": {
                mode: describe(workflow.run(Request(case["text"], spec, mode, budget)), mode)
                for mode in comparators
            },
        }))


if __name__ == "__main__":
    main()
