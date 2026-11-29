"""Score concept repairs against frozen outcomes and reference annotations."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from examples.evaluate_pilot import correct
from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_scope54 import _grounded
from examples.evaluate_scope553a import COHORTS, evaluate_forced_retrieval
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus
from examples.run_scope553d1 import EXPERIMENT, MIN_SHARED_TERMS


BASELINE_STRATEGY = "scoped_read"


def _decode(data: bytes) -> list[dict]:
    return [json.loads(line) for line in data.decode("utf-8-sig").splitlines()]


def evaluate_repair(
    records: list[dict], raw_source: bytes, raw_baseline: bytes, corpus_path: Path, raw_gold: bytes, cohorts: dict,
    *, schema: str = EXPERIMENT,
) -> dict:
    source, baseline = _decode(raw_source), _decode(raw_baseline)
    base_eval = evaluate_forced_retrieval(source, corpus_path, raw_gold, cohorts)
    if (not baseline or baseline[0].get("schema") != "aegis-scope-forensics-v1"
            or hashlib.sha256(raw_baseline).hexdigest() != cohorts["audit_sha256"]):
        raise ValueError("Expected the frozen 5.5.1 decision audit")
    baseline_rows = [row for row in baseline[1:] if row["strategy"] == BASELINE_STRATEGY]
    history = {row["case_id"]: row for row in baseline_rows}
    if len(history) != len(baseline_rows) or set(history) != {case["id"] for case in base_eval["cases"]}:
        raise ValueError("Baseline cases do not match the retrieval trace")
    checks = {
        "type": "collection", "schema": schema, "corpus_sha256": source[0]["corpus_sha256"],
        "source_mode": "bge", "min_shared_terms": MIN_SHARED_TERMS, "encoder": source[0]["encoder"],
        "source_trace_sha256": hashlib.sha256(raw_source).hexdigest(), "known_usd_micros": 0, "planner_calls": 0,
    }
    if not records or len(records) != len(source) or any(records[0].get(k) != v for k, v in checks.items()):
        raise ValueError("Replay must use the recorded BGE packets")

    corpus, _ = load_corpus(corpus_path)
    docs = {doc["id"]: doc for doc in corpus["documents"]}
    gold = json.loads(raw_gold)
    scored = iter(base_eval["cases"])
    cases = []
    for row, prior in zip(records[1:], source[1:], strict=True):
        if prior["type"] == "manifest":
            doc_id = prior["document_id"]
            keys = ("type", "document_id", "snapshot_sha256", "questions_sha256", "case_ids")
            if any(row.get(k) != prior[k] for k in keys):
                raise ValueError(f"Unexpected replay manifest for {doc_id}")
            snapshot = load_snapshot(corpus_path.parent / docs[doc_id]["document"])
            manifest = prior
            continue
        case = next(scored)
        case_id = case["id"]
        label = gold[doc_id][prior["id"]]
        before = history[case_id]
        if (any(row.get(k) != prior[k] or before["run"][k] != prior[k] for k in ("id", "question", "scope"))
                or before["reference"] != label or row["type"] != "case"):
            raise ValueError(f"Unexpected replay case or baseline for {case_id}")
        eligible = [field for field, value in prior["scope"].items() if value is None] == ["concept"]
        repair = row["repair"]
        proposal, fact = repair["proposal"], repair["fact"]
        if (row["eligible"] != eligible or (proposal is not None and not eligible)
                or (fact is not None) != (repair["reason"] == "verified")
                or (fact is not None and (proposal is None or repair["gate"]["status"] != "pass"))):
            raise ValueError(f"Inconsistent repair for {case_id}")
        if eligible and before["run"]["outcome"] != "clarify":
            raise ValueError(f"Expected the original clarification for {case_id}")
        intent = repair.get("intent") if schema != EXPERIMENT else None
        if intent is not None and intent["outcome"] == "abstain":
            inferred = prior["scope"] | {"concept": intent["requested_concept"]}
            after_outcome, after_correct = "abstain", inferred == label["scope"] and correct(
                {"outcome": "abstain", "fact": None}, label, manifest,
            )
        elif fact is None:
            after_outcome, after_correct = before["run"]["outcome"], before["correct"]
        else:
            recorded_packet = prior["retrieval"]["bge"]["trace"]
            if not recorded_packet or any(span not in recorded_packet["citations"] for span in fact["citations"]):
                raise ValueError(f"Repair cited evidence outside the packet for {case_id}")
            answer = {"outcome": "answer", "fact": fact, "scope": prior["scope"] | {"concept": proposal}}
            after_outcome, after_correct = "answer", (
                answer["scope"] == label["scope"] and correct(answer, label, manifest) and _grounded(answer, snapshot)
            )
        cases.append({
            "id": case_id, "cohort": case["cohort"], "eligible": eligible, "reason": repair["reason"],
            "expected_outcome": label["outcome"], "expected_concept": label["scope"]["concept"],
            "proposal": proposal, "baseline_outcome": before["run"]["outcome"], "outcome": after_outcome,
            "baseline_correct": before["correct"], "correct": after_correct, "added_ms": row["added_ms"],
        })
    eligible_cases = [case for case in cases if case["eligible"]]
    proposals = [case for case in eligible_cases if case["proposal"] is not None]
    return {
        "manifest": records[0], "baseline_strategy": BASELINE_STRATEGY, "cases": cases,
        "baseline_correct": sum(case["baseline_correct"] for case in cases),
        "correct": sum(case["correct"] for case in cases), "eligible": len(eligible_cases),
        "eligible_by_cohort": dict(Counter(case["cohort"] for case in eligible_cases)),
        "eligible_reasons": dict(Counter(case["reason"] for case in eligible_cases)),
        "proposed": len(proposals),
        "correct_proposals": sum(case["proposal"] == case["expected_concept"] for case in proposals),
        "rescued": [case["id"] for case in cases if not case["baseline_correct"] and case["correct"]],
        "lost": [case["id"] for case in cases if case["baseline_correct"] and not case["correct"]],
        "new_incorrect_answers": [case["id"] for case in cases if not case["correct"]
                                  and case["baseline_outcome"] != "answer" and case["outcome"] == "answer"],
        "controls_preserved": sum(case["cohort"] == "correct_answers" and case["correct"] for case in cases),
        "added_latency_ms": summarize_ms([case["added_ms"] for case in eligible_cases]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--source", type=Path, required=True, help="Frozen 5.5.3 A retrieval JSONL")
    parser.add_argument("--baseline", type=Path, required=True, help="Frozen 5.5.1 audit JSONL")
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    parser.add_argument("--cohorts", type=Path, default=COHORTS)
    args = parser.parse_args()
    print(json.dumps(evaluate_repair(
        _decode(args.trace.read_bytes()), args.source.read_bytes(), args.baseline.read_bytes(),
        args.corpus, args.gold.read_bytes(), json.loads(args.cohorts.read_bytes()),
    ), indent=2))


if __name__ == "__main__":
    main()
