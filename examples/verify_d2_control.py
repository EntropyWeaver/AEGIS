"""Verify the frozen D.2 control from an evaluation trace and replay section inference."""

import argparse
import hashlib
import json
from pathlib import Path

from examples.run_scope54 import SCOPE54
from examples.run_section_inference import assess, replay

MANIFEST = Path(__file__).parents[1] / "docs" / "d2-control-manifest.json"
ARMS = ("bm25", "bge", "hybrid")


def canonical_sha(value):
    binary = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(binary).hexdigest()


def verify_control(records, control):
    """Match inputs and per-query semantics while allowing timing variation."""
    if not records or records[0].get("type") != "collection":
        raise ValueError("Missing evaluated collection header")
    header = records[0]
    for key in (
        "corpus_sha256",
        "gold_sha256",
        "config",
        "budget",
        "policy",
        "resolver",
        "planner",
        "min_shared_terms",
    ):
        if header.get(key) != control[key]:
            raise ValueError(f"Control input differs: {key}")
    if header["encoder"] != control["environment"]["encoder"]:
        raise ValueError("Unexpected BGE revision")

    documents = control["documents"]
    keys = (
        "document_id",
        "snapshot_sha256",
        "questions_sha256",
        "case_ids",
        "scope_complete",
    )
    expected = [{k: d[k] for k in keys} for d in documents]
    actual = [{k: r[k] for k in keys} for r in records[1:] if r["type"] == "manifest"]
    if actual != expected:
        raise ValueError(
            "Document manifests differ from the frozen snapshots or questions"
        )

    cases = [row for row in records[1:] if row["type"] == "case"]
    case_ids = [(row["document"], row["id"]) for row in cases]
    expected_ids = [
        (d["document_id"], case) for d in documents for case in d["case_ids"]
    ]
    if case_ids != expected_ids:
        raise ValueError("Control case IDs differ or are out of order")
    signatures = [
        {
            "id": f'{row["document"]}/{row["id"]}',
            "resolution": row["scope"],
            "repair": row["d2"],
            "outputs": row["evaluation"]["outputs"],
            "verdicts": row["evaluation"]["correct"],
            "packets": {arm: row["forced"]["arms"][arm]["citations"] for arm in ARMS},
        }
        for row in cases
    ]
    observed_sha = canonical_sha(sorted(signatures, key=lambda x: x["id"]))
    if observed_sha != control["semantic_outputs_sha256"]:
        raise ValueError(
            f"Decisions, repairs or ordered packets differ: {observed_sha}"
        )
    return cases


def cpython_regression(records, verified_cases):
    """Rebuild the D.2 comparator only after the control matches the frozen fingerprint."""
    corpus = SCOPE54 / "manifest.json"
    baseline = [
        {
            "type": "case",
            "question": row["question"],
            "evaluation": {
                "id": f'{row["document"]}/{row["id"]}',
                "correct": row["evaluation"]["correct"]["d2"],
                "outcome": row["evaluation"]["outputs"]["d2"]["outcome"],
            },
        }
        for row in verified_cases
    ]
    gold = (SCOPE54 / "gold.json").read_bytes()
    if hashlib.sha256(gold).hexdigest() != records[0]["gold_sha256"]:
        raise ValueError("Unexpected regression annotations")
    summary, _ = assess(
        list(replay(records, corpus)), baseline, json.loads(gold), corpus
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "audit", type=Path, help="Output of examples.evaluate_retrieval_audit"
    )
    parser.add_argument("--control", type=Path, default=MANIFEST)
    parser.add_argument("--cpython-summary", type=Path)
    args = parser.parse_args()
    control = json.loads(args.control.read_bytes())
    records = [json.loads(line) for line in args.audit.read_bytes().splitlines()]
    cases = verify_control(records, control)
    if args.cpython_summary is not None:
        summary = cpython_regression(records, cases)
        args.cpython_summary.write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "semantic_outputs_sha256": control["semantic_outputs_sha256"],
                "verified_cases": len(cases),
                "ordered_packets": len(ARMS) * len(cases),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
