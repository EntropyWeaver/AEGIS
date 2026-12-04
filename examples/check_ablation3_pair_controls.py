"""Audit the two hazardous pair proposals without sending answers to a user."""

import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path

from aegis.evidence import QuerySpec, verify_lookup
from examples.run_lookup import load_snapshot, parse_scope
from examples.run_scope54 import SCOPE54, load_corpus

IDS = {"cpython-http/redirect", "nist-codata/proton-lifetime"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path, help="5.5.3 evaluated BGE-pair JSONL")
    args = parser.parse_args()
    corpus, _ = load_corpus(SCOPE54 / "manifest.json")
    docs = {doc["id"]: doc for doc in corpus["documents"]}
    results = {}
    for line in args.audit.read_bytes().splitlines():
        row = json.loads(line)
        evaluation = row.get("evaluation", {})
        case = evaluation.get("id")
        if case not in IDS:
            continue
        name = case.split("/", 1)[0]
        snapshot = load_snapshot(SCOPE54 / docs[name]["document"])
        proposal, rival = row["arms"]["bge"]["ranking"][:2]
        original = parse_scope(row["scope"])
        guessed = replace(
            original, concept=proposal["concept"], section=proposal["section"]
        )
        spans = tuple(
            snapshot.cite(cell.address)
            for cell in snapshot.cells
            if cell.scope == guessed
        )
        # With the same authentic spans, isolate the effect of filling fields from the ranker.
        unresolved = verify_lookup(QuerySpec(original), snapshot, spans)
        forced = verify_lookup(QuerySpec(guessed), snapshot, spans)
        results[case] = {
            "expected": evaluation["expected_outcome"],
            "proposal": proposal,
            "rival": rival,
            "original_scope": asdict(original),
            "proposed_scope": asdict(guessed),
            "unresolved": asdict(unresolved),
            "forced": asdict(forced),
        }
    if set(results) != IDS:
        raise ValueError("Both controls must be present in the frozen audit")
    print(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    main()
