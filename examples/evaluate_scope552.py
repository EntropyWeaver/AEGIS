"""Score the paired annotated-scope experiment on the original 5.4 labels."""

import argparse
import hashlib
import json
from pathlib import Path

from aegis.workflow import TextStrategy
from examples.audit_scope54 import _audit_run
from examples.evaluate_routing_pairs import _rate, _summary
from examples.evaluate_scope54 import _observe, evaluate_text_scope
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus
from examples.run_scope552 import EXPERIMENT


def _metrics(runs: list[dict], verdicts: list[bool]) -> dict:
    after_resolution = []
    for run in runs:
        resolution_ms = next(event["elapsed_ms"] for event in run["events"] if event["stage"] == "resolve_scope")
        after_resolution.append(run | {"elapsed_ms": run["elapsed_ms"] - resolution_ms})
    return {
        **_summary(runs, verdicts),
        "after_resolution_latency_ms": _summary(after_resolution, verdicts)["latency_ms"],
        "read_stages": sum(any(event["stage"] == "read" for event in run["events"]) for run in runs),
    }


def _summary_for_strategy(pairs: list[dict], strategy: TextStrategy) -> dict:
    inferred = [pair["inferred"][strategy] for pair in pairs]
    oracle = [pair["oracle"][strategy] for pair in pairs]
    gained = [b["case_id"] for a, b in zip(inferred, oracle, strict=True) if not a["correct"] and b["correct"]]
    lost = [a["case_id"] for a, b in zip(inferred, oracle, strict=True) if a["correct"] and not b["correct"]]
    recovered_answerable = [b["case_id"] for a, b in zip(inferred, oracle, strict=True)
                            if a["reference"]["outcome"] == "answer" and not a["correct"] and b["correct"]]
    answerable_misses = sum(a["reference"]["outcome"] == "answer" and not a["correct"] for a in inferred)
    return {
        "inferred": _metrics([a["run"] for a in inferred], [a["correct"] for a in inferred]),
        "oracle": _metrics([b["run"] for b in oracle], [b["correct"] for b in oracle]),
        "gained": gained,
        "lost": lost,
        "answerable_rescue": _rate(len(recovered_answerable), answerable_misses),
        "rescued_answerable_cases": recovered_answerable,
        "remaining_failures": [{
            "case_id": b["case_id"], "expected_outcome": b["reference"]["outcome"],
            "outcome": b["run"]["outcome"], "reason": b["run"]["reason"],
            "initial_verification": b["run"]["initial_verification"],
            "final_verification": b["run"]["final_verification"],
            "expected_citation_retrieved": b["expected_citation_retrieved"],
            "first_divergence": b["first_divergence"],
        } for b in oracle if not b["correct"]],
    }


def evaluate_scope_oracle(records: list[dict], corpus_path: Path, raw_gold: bytes) -> dict:
    if (not records or records[0].get("experiment") != EXPERIMENT
            or records[0].get("gold_sha256") != hashlib.sha256(raw_gold).hexdigest()):
        raise ValueError("Expected an oracle trace paired with the frozen gold references")
    gold = json.loads(raw_gold)
    inferred_eval = evaluate_text_scope(records, corpus_path, gold)
    inferred_by_id = {case["id"]: case for case in inferred_eval["cases"]}
    corpus, _ = load_corpus(corpus_path)
    docs = {doc["id"]: doc for doc in corpus["documents"]}
    controls, pairs = [], []
    for line, row in enumerate(records[1:], start=2):
        if row["type"] == "manifest":
            manifest = row
            doc = docs[manifest["document_id"]]
            snapshot = load_snapshot(corpus_path.parent / doc["document"])
            continue
        label = gold[manifest["document_id"]][row["id"]]
        case_id = f"{manifest['document_id']}/{row['id']}"
        inferred = inferred_by_id[case_id]
        if any(value is None for value in label["scope"].values()):
            if row["oracle_runs"] is not None:
                raise ValueError(f"Oracle run for an incomplete reference: {case_id}")
            controls.append({"case_id": case_id, "expected_outcome": label["outcome"],
                             "correct": inferred["correct"], "outcomes": inferred["outcomes"]})
            continue
        oracle_runs = row["oracle_runs"]
        if not oracle_runs or any(run["scope"] != label["scope"] for run in oracle_runs.values()):
            raise ValueError(f"Invalid or missing oracle scope for {case_id}")
        question = {"text": row["runs"][TextStrategy.HYBRID_READ]["question"]}
        oracle = _observe(row | {"runs": oracle_runs}, question, label, manifest, snapshot)
        pairs.append({
            "case_id": case_id,
            "inferred": {name: _audit_run(inferred, label, manifest, run, name, line)
                         for name, run in row["runs"].items()},
            "oracle": {name: _audit_run(oracle, label, manifest, run, name, line)
                       for name, run in oracle_runs.items()},
        })
    return {
        "manifest": records[0], "eligible_cases": len(pairs), "partial_reference_controls": controls,
        "strategies": {arm: _summary_for_strategy(pairs, arm) for arm in TextStrategy},
        "cases": [{
            "id": pair["case_id"],
            "trace_line": pair["inferred"][TextStrategy.HYBRID_READ]["trace_line"],
            "expected_outcome": pair["inferred"][TextStrategy.HYBRID_READ]["reference"]["outcome"],
            "inferred_correct": {arm: run["correct"] for arm, run in pair["inferred"].items()},
            "oracle_correct": {arm: run["correct"] for arm, run in pair["oracle"].items()},
        } for pair in pairs],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.trace.read_text(encoding="utf-8-sig").splitlines()]
    print(json.dumps(evaluate_scope_oracle(records, args.corpus, args.gold.read_bytes()), indent=2))


if __name__ == "__main__":
    main()
