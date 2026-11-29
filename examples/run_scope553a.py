"""Run local retrieval on every question, including those with incomplete scope."""

import argparse
import json
import platform
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from aegis.retrieval import RetrievalIndex, SearchConfig, SearchMode
from aegis.scope_resolution import ScopeResolver
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, build_encoder, load_corpus, load_questions


EXPERIMENT = "aegis-forced-local-retrieval-v1"
MODES = tuple(SearchMode)
CONFIG = SearchConfig(seed_k=8, packet_tokens=768)


def run_search(index: RetrievalIndex, text: str, mode: SearchMode, entity: str | None) -> dict:
    start = perf_counter_ns()
    try:
        trace = index.search(text, mode, entity=entity)
    except Exception as error:  # Keep an operational failure in the experiment denominator.
        return {"error": type(error).__name__, "detail": str(error),
                "elapsed_ms": (perf_counter_ns() - start) / 1_000_000, "trace": None}
    return {"error": None, "elapsed_ms": trace.retrieval_ms, "trace": asdict(trace)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    args = parser.parse_args()
    corpus, digest = load_corpus(args.corpus)
    encoder, load_ms = build_encoder(args.encoder, args.offline_encoder)
    print(json.dumps({
        "type": "collection", "schema": EXPERIMENT, "split": corpus["split"], "corpus_sha256": digest,
        "document_ids": [doc["id"] for doc in corpus["documents"]],
        "modes": MODES, "config": asdict(CONFIG), "resolver": ScopeResolver.version,
        "encoder": encoder.tokenizer_id, "encoder_load_ms": load_ms, "python": platform.python_version(),
        "torch": version("torch") if args.encoder == "bge" else None, "planner_calls": 0, "known_usd_micros": 0,
    }))

    for doc in corpus["documents"]:
        snapshot = load_snapshot(args.corpus.parent / doc["document"])
        if snapshot.document_id != doc["id"]:
            raise ValueError(f"Unexpected snapshot ID for {doc['id']}")
        questions, questions_hash = load_questions(args.corpus.parent / doc["questions"])
        index = RetrievalIndex(snapshot, encoder, config=CONFIG)
        resolver = ScopeResolver(snapshot)
        print(json.dumps({
            "type": "manifest", "document_id": doc["id"], "group": doc["group"],
            "snapshot_sha256": snapshot.sha256, "questions_sha256": questions_hash,
            "case_ids": [q["id"] for q in questions], "bm25_build_ms": index.bm25_build_ms,
            "dense_build_ms": index.bge_build_ms,
        }))
        for i, question in enumerate(questions):
            started = perf_counter_ns()
            resolution = resolver.resolve(question["text"])
            resolve_ms = (perf_counter_ns() - started) / 1_000_000
            entity = resolution.spec.scope.entity
            offset = i % len(MODES)
            order = MODES[offset:] + MODES[:offset]
            arms = {mode: run_search(index, question["text"], mode, entity) for mode in order}
            print(json.dumps({
                "type": "case", "id": question["id"], "question": question["text"],
                "scope": asdict(resolution.spec.scope), "entity_filter": entity,
                "resolve_ms": resolve_ms, "retrieval": arms,
            }))


if __name__ == "__main__":
    main()
