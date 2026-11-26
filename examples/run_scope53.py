"""Compare scoped recovery with the 5.2 policies without loading gold labels."""

import argparse
import hashlib
import json
import platform
from dataclasses import asdict, replace
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import QuerySpec
from aegis.retrieval import RetrievalIndex, ScopeCatalog, SearchConfig
from aegis.routing import Resources
from aegis.workflow import Request, SystemMode, Workflow
from examples.run_dev52 import EXPANDED_SEED_K, load_corpus
from examples.run_lookup import DEMO_POLICY, FIXTURES, load_snapshot, parse_scope
from examples.run_workflow import WORKFLOW_BUDGET, FixtureEncoder, describe_run, fixture_planner


SCOPE53 = FIXTURES / "scope53"
ARMS = ("narrow_read", "expand_read", "scope_read", "scope_only")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=SCOPE53 / "manifest.json")
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    parser.add_argument("--assume-complete", action="store_true",
                        help="For extracts without an explicit scope_complete declaration")
    args = parser.parse_args()
    corpus, digest = load_corpus(args.corpus)
    config = SearchConfig()
    start = perf_counter_ns()
    encoder = BGEEncoder(local_files_only=args.offline_encoder) if args.encoder == "bge" else FixtureEncoder()
    encoder_load_ms = (perf_counter_ns() - start) / 1_000_000
    print(json.dumps({
        "type": "collection", "schema": "aegis-scope-comparison-v1",
        "corpus_sha256": digest, "split": corpus["split"],
        "assume_complete": args.assume_complete,
        "document_ids": [doc["id"] for doc in corpus["documents"]],
        "encoder": encoder.tokenizer_id, "encoder_load_ms": encoder_load_ms,
        "python": platform.python_version(), "langgraph": version("langgraph"),
        "torch": version("torch") if args.encoder == "bge" else None,
        "planner": "fixture-v1", "config": asdict(config), "expanded_seed_k": EXPANDED_SEED_K,
    }))
    for doc in corpus["documents"]:
        snapshot = load_snapshot(args.corpus.parent / doc["document"])
        if snapshot.document_id != doc["id"]:
            raise ValueError(f"Unexpected snapshot ID for {doc['id']}")
        raw_queries = (args.corpus.parent / doc["queries"]).read_bytes()
        queries = json.loads(raw_queries)
        case_ids = [case["id"] for case in queries["cases"]]
        if not case_ids or len(case_ids) != len(set(case_ids)):
            raise ValueError(f"Duplicate or missing query IDs in {doc['id']}")
        index = RetrievalIndex(snapshot, encoder, config=config)
        start = perf_counter_ns()
        complete = doc.get("scope_complete", args.assume_complete)
        catalog = ScopeCatalog(snapshot, complete=complete)
        catalog_build_ms = (perf_counter_ns() - start) / 1_000_000
        workflow = Workflow(index, DEMO_POLICY, planner=fixture_planner, scope_catalog=catalog)
        print(json.dumps({
            "type": "manifest", "document_id": doc["id"], "snapshot_sha256": snapshot.sha256,
            "queries_sha256": hashlib.sha256(raw_queries).hexdigest(), "case_ids": case_ids,
            "scope_complete": complete, "catalog_build_ms": catalog_build_ms, "dense_build_ms": index.bge_build_ms,
            "policy": asdict(DEMO_POLICY), "budget": asdict(WORKFLOW_BUDGET),
            "agent_limits": asdict(workflow.limits),
        }))
        for case in queries["cases"]:
            spec = QuerySpec(parse_scope(queries["query_defaults"] | case["scope"]))
            budget = Resources(*case["budget"]) if "budget" in case else WORKFLOW_BUDGET
            request = Request(case["text"], spec, SystemMode.AEGIS, budget)
            result = workflow.compare_scope(request, expanded_seed_k=EXPANDED_SEED_K)
            runs = {}
            for arm in ("narrow", *ARMS):
                run = getattr(result, arm)
                mode = SystemMode.HYBRID if arm in ("narrow", "scope_only") else SystemMode.AEGIS
                row = describe_run(case["id"], replace(request, mode=mode), run)
                if arm != "narrow":
                    row.pop("hybrid")
                if run.scope_packet is not None:
                    row["scope_packet"] = asdict(run.scope_packet)
                runs[arm] = row
            print(json.dumps({"type": "case", "id": case["id"], "budget": asdict(budget), "runs": runs}))


if __name__ == "__main__":
    main()
