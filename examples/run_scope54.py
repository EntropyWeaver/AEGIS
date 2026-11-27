"""Evaluate text lookup from questions and snapshots, without reading annotations."""

import argparse
import hashlib
import json
import platform
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.retrieval import Encoder, RetrievalIndex, ScopeCatalog, SearchConfig
from aegis.scope_resolution import ScopeResolver
from aegis.workflow import Request, SystemMode, TextStrategy, Workflow
from examples.run_lookup import DEMO_POLICY, FIXTURES, load_snapshot
from examples.run_workflow import WORKFLOW_BUDGET, FixtureEncoder, describe_run, fixture_planner


SCOPE54 = FIXTURES / "scope54"


def load_corpus(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    corpus = json.loads(raw)
    if corpus["schema"] != "aegis-text-scope-corpus-v1" or corpus["split"] != "development":
        raise ValueError("Expected a text scope development corpus")
    ids = [doc["id"] for doc in corpus["documents"]]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("Expected nonempty, unique document IDs")
    return corpus, hashlib.sha256(raw).hexdigest()


def load_questions(path: Path) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    questions = json.loads(raw)["cases"]
    if not questions or any(set(case) != {"id", "text"} or not case["text"].strip() for case in questions):
        raise ValueError("Expected question records containing only ID and text")
    if len({case["id"] for case in questions}) != len(questions):
        raise ValueError("Expected unique question IDs")
    return questions, hashlib.sha256(raw).hexdigest()


def build_encoder(name: str, offline: bool) -> tuple[Encoder, float]:
    start = perf_counter_ns()
    encoder = BGEEncoder(local_files_only=offline) if name == "bge" else FixtureEncoder()
    return encoder, (perf_counter_ns() - start) / 1_000_000


def collection_manifest(corpus: dict, corpus_hash: str, config: SearchConfig,
                        encoder: Encoder, encoder_load_ms: float) -> dict:
    return {
        "type": "collection", "schema": "aegis-text-scope-run-v1", "split": corpus["split"],
        "corpus_sha256": corpus_hash, "document_ids": [doc["id"] for doc in corpus["documents"]],
        "strategies": list(TextStrategy), "resolver": ScopeResolver.version, "planner": "fixture-v1",
        "encoder": encoder.tokenizer_id, "encoder_load_ms": encoder_load_ms,
        "python": platform.python_version(), "langgraph": version("langgraph"),
        "torch": version("torch") if isinstance(encoder, BGEEncoder) else None,
        "config": asdict(config), "policy": asdict(DEMO_POLICY), "budget": asdict(WORKFLOW_BUDGET),
    }


def iter_documents(corpus_path: Path, corpus: dict, encoder: Encoder, config: SearchConfig):
    for doc in corpus["documents"]:
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        if snapshot.document_id != doc["id"]:
            raise ValueError(f"Unexpected snapshot ID for {doc['id']}")
        questions, questions_hash = load_questions(corpus_path.parent / doc["questions"])
        index = RetrievalIndex(snapshot, encoder, config=config)
        catalog = ScopeCatalog(snapshot, complete=doc["scope_complete"])
        start = perf_counter_ns()
        resolver = ScopeResolver(snapshot)
        build_ms = (perf_counter_ns() - start) / 1_000_000
        workflow = Workflow(index, DEMO_POLICY, planner=fixture_planner, scope_catalog=catalog)
        manifest = {
            "type": "manifest", "document_id": doc["id"], "group": doc["group"],
            "snapshot_sha256": snapshot.sha256, "questions_sha256": questions_hash,
            "scope_complete": catalog.complete, "resolver_build_ms": build_ms,
            "dense_build_ms": index.bge_build_ms, "case_ids": [case["id"] for case in questions],
        }
        yield manifest, workflow, resolver, questions


def text_run_record(workflow: Workflow, resolver: ScopeResolver, case: dict,
                    strategy: TextStrategy, *, audit: bool) -> dict:
    text_run = workflow.run_text(case["text"], WORKFLOW_BUDGET, resolver, strategy=strategy)
    request = Request(case["text"], text_run.resolution.spec, SystemMode.AEGIS, WORKFLOW_BUDGET)
    run = describe_run(case["id"], request, text_run.run)
    if audit:
        packet = text_run.run.scope_packet
        run["scope_packet"] = asdict(packet) if packet is not None else None
    else:
        run.pop("hybrid")
    run["mode"] = strategy
    run["resolution"] = [asdict(field) for field in text_run.resolution.fields]
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    parser.add_argument("--audit", action="store_true", help="Keep retrieval packets in the trace")
    args = parser.parse_args()
    corpus, corpus_hash = load_corpus(args.corpus)
    config = SearchConfig()
    encoder, load_ms = build_encoder(args.encoder, args.offline_encoder)
    print(json.dumps(collection_manifest(corpus, corpus_hash, config, encoder, load_ms)))
    for manifest, workflow, resolver, questions in iter_documents(args.corpus, corpus, encoder, config):
        print(json.dumps(manifest))
        for i, case in enumerate(questions):
            strategies = tuple(TextStrategy)
            # Rotate arm order so the same route is not always first after loading.
            order = strategies[i % len(strategies):] + strategies[:i % len(strategies)]
            runs = {
                strategy: text_run_record(workflow, resolver, case, strategy, audit=args.audit)
                for strategy in order
            }
            print(json.dumps({"type": "case", "id": case["id"], "runs": runs}))


if __name__ == "__main__":
    main()
