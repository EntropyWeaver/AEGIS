"""Compare inferred and annotated scope inside the frozen text experiment."""

import argparse
import hashlib
import json
from pathlib import Path

from aegis.evidence import QuerySpec
from aegis.retrieval import SearchConfig
from aegis.scope_resolution import ScopeResolution, ScopeResolver
from aegis.workflow import TextStrategy
from examples.run_lookup import parse_scope
from examples.run_scope54 import (
    SCOPE54, build_encoder, collection_manifest, iter_documents, load_corpus, text_run_record,
)


EXPERIMENT = "aegis-scope-oracle-v1"


class AnnotatedScopeResolver(ScopeResolver):
    """Supply only one question's annotated scope to the unchanged workflow."""

    def __init__(self, snapshot_sha256: str, question: str, spec: QuerySpec) -> None:
        if spec.scope.missing_fields():
            raise ValueError("An oracle requires a complete scope")
        self.snapshot_sha256 = snapshot_sha256
        self._question = question
        self._resolution = ScopeResolution(spec, ())

    def resolve(self, question: str) -> ScopeResolution:
        if question != self._question:
            raise ValueError("The annotation belongs to a different question")
        return self._resolution


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    args = parser.parse_args()
    corpus, digest = load_corpus(args.corpus)
    raw_gold = args.gold.read_bytes()
    # Discard outcome, answer and citations before constructing any requests.
    scopes = {
        doc: {case: parse_scope(label["scope"]) for case, label in labels.items()}
        for doc, labels in json.loads(raw_gold).items()
    }
    config = SearchConfig()
    encoder, load_ms = build_encoder(args.encoder, args.offline_encoder)
    header = collection_manifest(corpus, digest, config, encoder, load_ms)
    if set(scopes) != set(header["document_ids"]):
        raise ValueError("Oracle and corpus document IDs do not match")
    header.update(experiment=EXPERIMENT, gold_sha256=hashlib.sha256(raw_gold).hexdigest())
    print(json.dumps(header))
    strategies = tuple(TextStrategy)
    for manifest, workflow, resolver, questions in iter_documents(args.corpus, corpus, encoder, config):
        annotations = scopes[manifest["document_id"]]
        if set(annotations) != set(manifest["case_ids"]):
            raise ValueError(f"Oracle and corpus question IDs do not match for {manifest['document_id']}")
        print(json.dumps(manifest))
        for i, case in enumerate(questions):
            spec = QuerySpec(annotations[case["id"]])
            providers = [("runs", resolver)]
            if not spec.scope.missing_fields():
                providers.append(("oracle_runs", AnnotatedScopeResolver(
                    manifest["snapshot_sha256"], case["text"], spec,
                )))
            row = {"type": "case", "id": case["id"], "runs": {}, "oracle_runs": None}
            for name, _ in providers:
                row[name] = {}
            order = strategies[i % len(strategies):] + strategies[:i % len(strategies)]
            if i % 2:
                providers.reverse()
            for strategy in order:
                for name, provider in providers:
                    row[name][strategy] = text_run_record(workflow, provider, case, strategy, audit=True)
            print(json.dumps(row))


if __name__ == "__main__":
    main()
