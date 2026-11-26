"""Observe hybrid and hybrid-plus-READ from the same search without paid calls."""

import argparse
import hashlib
import json
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path

from aegis.bge import BGEEncoder
from aegis.evidence import DocumentSnapshot, QuerySpec
from aegis.retrieval import Encoder, RetrievalIndex, SearchConfig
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
    encoder = BGEEncoder(local_files_only=args.offline_encoder) if args.encoder == "bge" else FixtureEncoder()
    for row in routing_records(
        load_snapshot(args.document), args.queries.read_bytes(), encoder, config, args.expanded_seed_k,
        expansion=args.expansion, comparators=args.comparators,
    ):
        print(json.dumps(row))


def routing_records(
    snapshot: DocumentSnapshot, raw_queries: bytes, encoder: Encoder,
    config: SearchConfig, expanded_seed_k: int, *,
    expansion: bool = False, comparators: bool = False, observe_read: bool = False,
) -> Iterator[dict]:
    queries = json.loads(raw_queries)
    case_ids = [case["id"] for case in queries["cases"]]
    if not case_ids or len(case_ids) != len(set(case_ids)):
        raise ValueError("Expected nonempty unique query IDs")
    index = RetrievalIndex(snapshot, encoder, config=config)
    workflow = Workflow(index, DEMO_POLICY, planner=fixture_planner)
    modes = [SystemMode.READ, SystemMode.AGENTIC_RAG] if comparators else []
    yield {
        "type": "manifest",
        "schema": "aegis-expansion-v1" if expansion else "aegis-routing-pairs-v1",
        "document_id": snapshot.document_id, "snapshot_sha256": snapshot.sha256,
        "queries_sha256": hashlib.sha256(raw_queries).hexdigest(), "cases": case_ids,
        "config": asdict(config), "expanded_seed_k": expanded_seed_k,
        "encoder": index.tokenizer_id, "planner": "fixture-v1", "comparators": modes,
        "expansion_policy": "recoverable-gap-v1" if expansion else None,
        "policy": asdict(DEMO_POLICY), "budget": asdict(WORKFLOW_BUDGET),
        "agent_limits": asdict(workflow.limits),
        "index_ms": {"fragments": index.fragment_build_ms, "bm25": index.bm25_build_ms,
                     "dense": index.bge_build_ms},
    }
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

        if expansion:
            result = workflow.compare_expansion(
                request, expanded_seed_k=expanded_seed_k, observe_read=observe_read,
            )
            row = {
                "type": "expansion", "id": case["id"], "budget": asdict(budget),
                "narrow": describe(result.narrow, SystemMode.HYBRID, include_hybrid=True),
                "wide_fixed": describe(result.wide_fixed, SystemMode.HYBRID, include_hybrid=True),
                "narrow_read": describe(result.narrow_read, SystemMode.AEGIS),
                "expand_local": describe(result.expand_local, SystemMode.HYBRID),
                "expand_read": describe(result.expand_read, SystemMode.AEGIS),
                "expanded": result.expanded,
                "comparators": {
                    mode: describe(workflow.run(Request(case["text"], spec, mode, budget)), mode)
                    for mode in modes
                },
            }
            if observe_read:
                row.update(
                    observed_narrow_read=describe(result.observed_narrow_read, SystemMode.AEGIS),
                    read_unobserved=result.read_unobserved,
                    narrow_route="read" if result.narrow_read is not result.narrow else "hybrid",
                )
            yield row
            continue

        pair = workflow.compare(request, expanded_seed_k=expanded_seed_k)
        yield {
            "type": "pair", "id": case["id"], "budget": asdict(budget),
            "hybrid": describe(pair.hybrid, SystemMode.HYBRID, include_hybrid=True),
            "expanded": describe(pair.expanded, SystemMode.HYBRID, include_hybrid=True),
            "with_read": describe(pair.with_read, SystemMode.AEGIS),
            "read_unobserved": pair.read_unobserved,
            "adaptive": describe(pair.adaptive, SystemMode.AEGIS),
            "adaptive_route": "read" if pair.adaptive is pair.with_read else "hybrid",
            "comparators": {
                mode: describe(workflow.run(Request(case["text"], spec, mode, budget)), mode)
                for mode in modes
            },
        }


if __name__ == "__main__":
    main()
