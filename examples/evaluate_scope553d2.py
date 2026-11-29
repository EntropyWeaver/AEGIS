"""Audit D.2 against the original decisions and the frozen D.1 proposals."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from examples.evaluate_scope553a import COHORTS
from examples.evaluate_scope553d1 import _decode, evaluate_repair
from examples.run_scope54 import SCOPE54
from examples.run_scope553d2 import EXPERIMENT


def _check_same_proposal(previous: dict, current: dict) -> None:
    old, new = previous["repair"], current["repair"]
    intent = new.get("intent")
    valid = old["proposal"] == new["proposal"] and old["candidates"] == new["candidates"]
    if old["proposal"] is None:
        valid = valid and old == new
    elif intent is not None and intent["outcome"] == "supported":
        valid = valid and old == {key: value for key, value in new.items() if key != "intent"}
    else:
        valid = (valid and intent is not None and intent["outcome"] in {"clarify", "abstain"}
                 and new["reason"] == "intent_rejected" and new["gate"] is None and new["fact"] is None)
        if intent is not None and intent["outcome"] == "abstain":
            valid = valid and bool(intent["requested_concept"])
    if not valid:
        raise ValueError(f"D.2 diverges from the frozen proposal or verifier for {current['id']}")


def audit(
    before: bytes, after: bytes, source: bytes, baseline: bytes, corpus: Path, gold: bytes, cohorts: dict,
) -> tuple[dict, list[dict]]:
    old, new = _decode(before), _decode(after)
    d1 = evaluate_repair(old, source, baseline, corpus, gold, cohorts)
    d2 = evaluate_repair(new, source, baseline, corpus, gold, cohorts, schema=EXPERIMENT)
    trace = [new[0] | {
        "schema": "aegis-frozen-concept-intent-audit-v1",
        "d1_trace_sha256": hashlib.sha256(before).hexdigest(),
        "d2_trace_sha256": hashlib.sha256(after).hexdigest(),
        "baseline_trace_sha256": hashlib.sha256(baseline).hexdigest(),
        "gold_sha256": hashlib.sha256(gold).hexdigest(),
    }]
    cases = iter(zip(d1["cases"], d2["cases"], strict=True))
    for previous, current in zip(old[1:], new[1:], strict=True):
        if current["type"] == "manifest":
            trace.append(current)
            continue
        _check_same_proposal(previous, current)
        prior_score, score = next(cases)
        trace.append(current | {
            "d1_repair": previous["repair"], "d1_outcome": prior_score["outcome"], "d1_correct": prior_score["correct"],
            "evaluation": score,
        })
    summary = {key: value for key, value in d2.items() if key != "cases"}
    summary["d1_correct"] = d1["correct"]
    summary["d1_new_incorrect_answers"] = d1["new_incorrect_answers"]
    summary["intent_reasons"] = dict(Counter(
        row["repair"]["intent"]["reason"] for row in trace
        if row["type"] == "case" and "intent" in row["repair"]
    ))
    summary["decision_changes"] = [{
        "id": row["evaluation"]["id"], "d1": row["d1_outcome"], "d2": row["evaluation"]["outcome"],
        "d1_correct": row["d1_correct"], "d2_correct": row["evaluation"]["correct"], "intent": row["repair"]["intent"],
    } for row in trace if row["type"] == "case" and row["d1_outcome"] != row["evaluation"]["outcome"]]
    return summary, trace


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("d1", type=Path)
    parser.add_argument("d2", type=Path)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    parser.add_argument("--cohorts", type=Path, default=COHORTS)
    args = parser.parse_args()
    summary, trace = audit(
        args.d1.read_bytes(), args.d2.read_bytes(), args.source.read_bytes(), args.baseline.read_bytes(),
        args.corpus, args.gold.read_bytes(), json.loads(args.cohorts.read_bytes()),
    )
    args.audit.write_text("".join(json.dumps(row) + "\n" for row in trace), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
