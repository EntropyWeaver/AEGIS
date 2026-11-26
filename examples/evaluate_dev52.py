"""Score the development collection with labels held outside the runner."""

import argparse
import hashlib
import json
from itertools import groupby
from pathlib import Path

from examples.evaluate_routing_pairs import _rate, _summary, evaluate, evaluate_expansion
from examples.run_dev52 import DEV52, load_corpus
from examples.run_lookup import load_snapshot


ARMS = ("narrow_read", "wide_fixed", "expand_local", "expand_read")
ADDRESS_AXES = ("page", "line", "column")


def _diagnostic_row(row: dict) -> dict:
    return {
        "type": "pair", "id": row["id"], "hybrid": row["narrow"],
        "expanded": row["wide_fixed"] if row["narrow"]["hybrid"] is not None else None,
        "with_read": row["observed_narrow_read"], "read_unobserved": row["read_unobserved"],
        "adaptive": row["narrow_read"], "adaptive_route": row["narrow_route"], "comparators": {},
    }


def _arm_summary(cases: list[dict]) -> dict:
    return {
        arm: _summary([case["arms"][arm] for case in cases],
                      [case["correct"][arm] for case in cases])
        for arm in ARMS
    }


def _gold_rank(label: dict, evidence: dict | None) -> int | None:
    if evidence is None or label["outcome"] != "answer":
        return None
    addresses = {tuple(address) for address in label["citations"]}
    return next((
        rank for rank, hit in enumerate(evidence["fused"], 1)
        if tuple(hit["address"][axis] for axis in ADDRESS_AXES) in addresses
    ), None)


def evaluate_collection(records: list[dict], manifest_path: Path, gold: dict) -> dict:
    corpus, corpus_sha256 = load_corpus(manifest_path)
    if not records:
        raise ValueError("Expected a development collection trace")
    header, *records = records
    expected_ids = [doc["id"] for doc in corpus["documents"]]
    if (header.get("schema") != "aegis-development-expansion-v1"
            or header.get("type") != "collection" or header["split"] != corpus["split"]
            or header["corpus_sha256"] != corpus_sha256 or header["document_ids"] != expected_ids
            or set(gold) != set(expected_ids)):
        raise ValueError("Trace, corpus and label manifests do not match")

    groups = iter(groupby(records, key=lambda record: record["type"] == "manifest"))
    cases, by_document, expansions, routing = [], {}, {}, {}
    for doc in corpus["documents"]:
        doc_id = doc["id"]
        is_manifest, group = next(groups, (False, ()))
        manifests = list(group)
        if not is_manifest or len(manifests) != 1:
            raise ValueError(f"Expected a single manifest for {doc_id}")
        manifest = manifests[0]
        snapshot = load_snapshot(manifest_path.parent / doc["document"])
        query_hash = hashlib.sha256((manifest_path.parent / doc["queries"]).read_bytes()).hexdigest()
        if (manifest["schema"] != "aegis-expansion-v1" or manifest["document_id"] != doc_id
                or manifest["snapshot_sha256"] != snapshot.sha256 or manifest["queries_sha256"] != query_hash):
            raise ValueError(f"Unexpected inputs for {doc_id}")
        is_manifest, group = next(groups, (True, ()))
        if is_manifest:
            raise ValueError(f"Missing rows for {doc_id}")
        rows = list(group)
        labels = gold[doc_id]
        expansion = evaluate_expansion([manifest, *rows], labels)
        pair_manifest = manifest | {"schema": "aegis-routing-pairs-v1", "comparators": []}
        pair = evaluate([pair_manifest, *map(_diagnostic_row, rows)], labels)
        routing[doc_id] = pair["routing"]
        expansions[doc_id] = expansion["expansion"]
        doc_cases = []
        for row, verdicts, pair_verdicts in zip(rows, expansion["cases"], pair["cases"], strict=True):
            case_id = row["id"]
            label = labels[case_id]
            doc_cases.append({
                **verdicts, "id": f"{doc_id}/{case_id}", "tag": label["tag"],
                "domain": doc["domain"], "expected_outcome": label["outcome"],
                "gold_rrf_rank": _gold_rank(label, row["narrow"]["hybrid"]),
                "narrow_correct": pair_verdicts["correct"]["hybrid"],
                "forced_read_correct": pair_verdicts["correct"]["with_read"],
                "read_unobserved": row["read_unobserved"],
                "arms": {name: row[name] for name in ARMS},
            })
        cases.extend(doc_cases)
        by_document[doc_id] = {
            "domain": doc["domain"], "family": doc["family"], "cells": len(snapshot.cells),
            "manifest": manifest, "by_arm": expansion["by_arm"],
        }
    if next(groups, None) is not None:
        raise ValueError("Unexpected document rows after the end of the collection")

    expansion_keys = ("expanded", "local_corrections", "read_corrections_after_expansion",
                      "queries_with_read_avoided", "queries_with_read_added",
                      "fixed_wide_conflicts_after_narrow_pass")
    diagnostics = {}
    for key, value in next(iter(routing.values())).items():
        if isinstance(value, dict) and {"numerator", "denominator", "rate"} == value.keys():
            diagnostics[key] = _rate(
                sum(metrics[key]["numerator"] for metrics in routing.values()),
                sum(metrics[key]["denominator"] for metrics in routing.values()),
            )
        elif isinstance(value, list):
            diagnostics[key] = [f"{doc}/{case}" for doc, metrics in routing.items() for case in metrics[key]]
    diagnostics["read_unobserved"] = {
        f"{doc}/{case}": reason for doc, metrics in routing.items()
        for case, reason in metrics["read_unobserved"].items()
    }
    return {
        "manifest": header, "by_document": by_document, "by_arm": _arm_summary(cases),
        "by_tag": {tag: _arm_summary([case for case in cases if case["tag"] == tag])
                   for tag in sorted({case["tag"] for case in cases})},
        "expansion": {
            **{key: [f"{doc}/{case}" for doc, metrics in expansions.items() for case in metrics[key]]
               for key in expansion_keys},
            **{key: {arm: [f"{doc}/{case}" for doc, metrics in expansions.items()
                           for case in metrics[key][arm]] for arm in ARMS[1:]}
               for key in ("gains_vs_narrow_read", "losses_vs_narrow_read")},
        },
        "narrow_routing": diagnostics,
        "cases": [{key: value for key, value in case.items() if key != "arms"} for case in cases],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=DEV52 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=DEV52 / "gold.json")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.trace.read_text(encoding="utf-8-sig").splitlines()]
    gold = json.loads(args.gold.read_bytes())
    print(json.dumps(evaluate_collection(records, args.corpus, gold), indent=2))


if __name__ == "__main__":
    main()
