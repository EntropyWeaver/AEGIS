"""Score intent, verified answers and routing from the frozen text-run trace."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from itertools import groupby
from pathlib import Path

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceSpan, GateStatus, QuerySpec, verify_lookup
from aegis.workflow import TextStrategy
from examples.evaluate_routing_pairs import _rate, _score, _summary
from examples.run_lookup import load_snapshot, parse_scope
from examples.run_scope54 import SCOPE54, load_corpus, load_questions


def _grounded(run: dict, snapshot: DocumentSnapshot) -> bool:
    fact = run["fact"]
    if run["outcome"] != "answer" or not fact:
        return False
    try:
        spans = tuple(EvidenceSpan(
            span["document_id"], span["snapshot_sha256"], CellAddress(**span["address"]), span["text"],
        ) for span in fact["citations"])
        spec = QuerySpec(parse_scope(run["scope"]))
        gate = verify_lookup(spec, snapshot, spans)
        return (
            gate.status is GateStatus.PASS and gate.plan is not None
            and gate.plan.scope.unit == fact["unit"] and gate.plan.value == Decimal(fact["value"])
        )
    except (InvalidOperation, ValueError, TypeError, KeyError):
        return False


def _observe(row: dict, question: dict, label: dict, manifest: dict, snapshot: DocumentSnapshot) -> dict:
    runs = row["runs"]
    if runs.keys() != set(TextStrategy) or any(
        run["mode"] != strategy or run["id"] != row["id"] or run["question"] != question["text"]
        for strategy, run in runs.items()
    ):
        raise ValueError(f"Unexpected run records for {row['id']}")
    baseline = runs[TextStrategy.HYBRID_READ]
    predicted = baseline["scope"]
    if any(run["scope"] != predicted or run["resolution"] != baseline["resolution"] for run in runs.values()):
        raise ValueError(f"Strategies resolved different scopes for {row['id']}")
    expected = label["scope"]
    if predicted.keys() != expected.keys():
        raise ValueError(f"Unexpected scope fields for {row['id']}")
    grounded = {name: _grounded(run, snapshot) for name, run in runs.items()}
    exact = predicted == expected
    correct = {
        name: run["reason"] != "scope_packet_limit" and _score(run, label, manifest)
        and (run["outcome"] == "clarify" or exact)
        and (run["outcome"] != "answer" or grounded[name])
        for name, run in runs.items()
    }
    return {
        "id": f"{manifest['document_id']}/{row['id']}", "group": manifest["group"],
        "tag": label["tag"], "expected_outcome": label["outcome"], "expected": expected,
        "inferred": predicted, "grounded": grounded, "correct": correct, "runs": runs,
    }


def _complete(scope: dict) -> bool:
    return all(value is not None for value in scope.values())


def _escalated(run: dict) -> bool:
    return bool(run["navigation"] and run["navigation"]["model_calls"])


def _aggregate(cases: list[dict]) -> dict:
    exact_scope = [case for case in cases if case["expected"] == case["inferred"]]
    complete_gold = [case for case in cases if _complete(case["expected"])]
    complete_pred = [case for case in cases if _complete(case["inferred"])]
    complete_hits = sum(case["expected"] == case["inferred"] for case in complete_gold)
    by_field = {}
    for field in cases[0]["expected"]:
        expected = [case for case in cases if case["expected"][field] is not None]
        by_field[field] = _rate(sum(case["expected"][field] == case["inferred"][field] for case in expected),
                                len(expected))
    by_arm = {}
    for arm in TextStrategy:
        runs = [case["runs"][arm] for case in cases]
        wrong_scope_answers = [
            case["id"] for case in cases if case["grounded"][arm] and case["expected"] != case["inferred"]
        ]
        clarified = [case for case in cases if case["runs"][arm]["outcome"] == "clarify"]
        resolved_runs = [case["runs"][arm] for case in complete_pred]
        by_arm[arm] = {
            **_summary(runs, [case["correct"][arm] for case in cases]),
            "resolved_latency_ms": _summary(resolved_runs, [True] * len(resolved_runs))["latency_ms"],
            "escalations": sum(_escalated(run) for run in runs),
            "grounded_wrong_scope_answers": wrong_scope_answers,
            "incorrect_clarifications": [case["id"] for case in clarified if not case["correct"][arm]],
            "correct_answers": sum(case["correct"][arm] and case["expected_outcome"] == "answer" for case in cases),
            "correct_clarifications": sum(case["correct"][arm] for case in clarified),
            "correct_abstentions": sum(
                case["correct"][arm] and case["expected_outcome"] == "abstain" for case in cases
            ),
        }
    base = TextStrategy.HYBRID_READ
    scoped = TextStrategy.SCOPED_READ
    return {
        "scope": {
            "exact_all": _rate(len(exact_scope), len(cases)),
            "exact_when_reference_complete": _rate(complete_hits, len(complete_gold)),
            "complete_predictions": _rate(len(complete_pred), len(cases)),
            "complete_but_incorrect": [case["id"] for case in complete_pred if case["inferred"] != case["expected"]],
            "by_field_when_annotated": by_field,
        },
        "by_arm": by_arm,
        "scoped_vs_hybrid": {
            "gains": [case["id"] for case in cases if case["correct"][scoped] and not case["correct"][base]],
            "losses": [case["id"] for case in cases if case["correct"][base] and not case["correct"][scoped]],
            "read_avoided": [
                case["id"] for case in cases
                if _escalated(case["runs"][base]) and not _escalated(case["runs"][scoped])
            ],
        },
    }


def evaluate_text_scope(records: list[dict], corpus_path: Path, gold: dict) -> dict:
    corpus, digest = load_corpus(corpus_path)
    expected_docs = [doc["id"] for doc in corpus["documents"]]
    if not records:
        raise ValueError("Expected a complete text scope trace")
    header, *rows = records
    if (header.get("schema") != "aegis-text-scope-run-v1" or header.get("type") != "collection"
            or header.get("split") != corpus["split"] or header.get("corpus_sha256") != digest
            or header.get("document_ids") != expected_docs or set(gold) != set(expected_docs)
            or header.get("strategies") != list(TextStrategy)):
        raise ValueError("Trace, corpus and labels do not match")
    groups = iter(groupby(rows, key=lambda row: row["type"] == "manifest"))
    observations = []
    for doc in corpus["documents"]:
        doc_id = doc["id"]
        is_manifest, group = next(groups, (False, ()))
        manifests = list(group)
        questions, questions_hash = load_questions(corpus_path.parent / doc["questions"])
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        ids = [question["id"] for question in questions]
        checks = {
            "document_id": snapshot.document_id, "group": doc["group"],
            "snapshot_sha256": snapshot.sha256, "questions_sha256": questions_hash,
            "scope_complete": doc["scope_complete"], "case_ids": ids,
        }
        if (not is_manifest or len(manifests) != 1 or snapshot.document_id != doc_id
                or any(manifests[0].get(key) != value for key, value in checks.items())):
            raise ValueError(f"Unexpected trace manifest for {doc_id}")
        is_manifest, group = next(groups, (True, ()))
        cases = list(group)
        if (is_manifest or [row["id"] for row in cases] != ids or set(ids) != set(gold[doc_id])
                or any(row["type"] != "case" for row in cases)):
            raise ValueError(f"Unexpected cases for {doc_id}")
        observations.extend(
            _observe(row, question, gold[doc_id][row["id"]], manifests[0], snapshot)
            for row, question in zip(cases, questions, strict=True)
        )
    if next(groups, None) is not None:
        raise ValueError("Unexpected records after the last document")
    return {
        "manifest": header, **_aggregate(observations),
        "by_group": {
            group: _aggregate([case for case in observations if case["group"] == group])
            for group in sorted({case["group"] for case in observations})
        },
        "cases": [
            {key: value for key, value in case.items() if key != "runs"} | {
                "outcomes": {arm: run["outcome"] for arm, run in case["runs"].items()},
            }
            for case in observations
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.trace.read_text(encoding="utf-8-sig").splitlines()]
    gold = json.loads(args.gold.read_bytes())
    print(json.dumps(evaluate_text_scope(records, args.corpus, gold), indent=2))


if __name__ == "__main__":
    main()
