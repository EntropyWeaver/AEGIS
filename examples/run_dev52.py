"""Run the phase 5.2 development collection without opening reference labels."""

import argparse
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.retrieval import SearchConfig
from examples.run_lookup import FIXTURES, load_snapshot
from examples.run_routing_pairs import routing_records
from examples.run_workflow import FixtureEncoder


DEV52 = FIXTURES / "dev52"
EXPANDED_SEED_K = 16


def load_corpus(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    corpus = json.loads(raw)
    if corpus["schema"] != "aegis-development-corpus-v1" or corpus["split"] != "development":
        raise ValueError("Expected a development corpus")
    documents = corpus["documents"]
    ids = {doc["id"] for doc in documents}
    if not ids or len(ids) != len(documents):
        raise ValueError("Expected nonempty, unique document IDs")
    return corpus, hashlib.sha256(raw).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEV52 / "manifest.json")
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    args = parser.parse_args()
    corpus, sha256 = load_corpus(args.corpus)
    start = perf_counter_ns()
    encoder = BGEEncoder(local_files_only=args.offline_encoder) if args.encoder == "bge" else FixtureEncoder()
    encoder_load_ms = (perf_counter_ns() - start) / 1_000_000
    documents = corpus["documents"]
    print(json.dumps({
        "type": "collection", "schema": "aegis-development-expansion-v1",
        "corpus_sha256": sha256, "split": corpus["split"],
        "document_ids": [doc["id"] for doc in documents],
        "python": platform.python_version(), "langgraph": version("langgraph"),
        "torch": version("torch") if args.encoder == "bge" else None,
        "encoder_load_ms": encoder_load_ms,
    }))
    for doc in documents:
        snapshot = load_snapshot(args.corpus.parent / doc["document"])
        if snapshot.document_id != doc["id"]:
            raise ValueError(f"Unexpected snapshot ID for {doc['id']}")
        raw_queries = (args.corpus.parent / doc["queries"]).read_bytes()
        records = routing_records(
            snapshot, raw_queries, encoder, SearchConfig(), EXPANDED_SEED_K,
            expansion=True, observe_read=True,
        )
        for row in records:
            print(json.dumps(row))


if __name__ == "__main__":
    main()
