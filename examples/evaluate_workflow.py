"""Validate workflow traces using reference facts and outcomes kept outside inference."""

import argparse
import json
import statistics
import sys
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path


def evaluate(lines: Iterable[str], gold: dict) -> tuple[dict, list[str]]:
    rows = iter(lines)
    manifest = json.loads(next(rows, "{}"))
    if manifest.get("type") != "manifest":
        raise ValueError("Expected manifest before workflow rows")
    expected = {(mode, case) for mode in manifest["modes"] for case in gold}
    seen = set()
    samples = {mode: [] for mode in manifest["modes"]}
    failures = []
    for line in rows:
        row = json.loads(line)
        mode, case = row["mode"], row["id"]
        key = (mode, case)
        if row.get("type") != "lookup" or key not in expected or key in seen:
            raise ValueError(f"Unexpected or duplicate workflow row: {key}")
        seen.add(key)
        samples[mode].append(row)
        reference = gold[case]
        if row["outcome"] != reference["outcomes"][mode]:
            failures.append(f"{mode}/{case}: unexpected outcome {row['outcome']}")
        fact = row["fact"]
        if row["outcome"] == "answer":
            wanted = reference.get("fact")
            citations = [] if fact is None else [
                [s["address"][k] for k in ("page", "line", "column")] for s in fact["citations"]
            ]
            if (fact is None or wanted is None or Decimal(fact["value"]) != Decimal(wanted["value"])
                    or fact["unit"] != wanted["unit"] or citations != wanted["addresses"]):
                failures.append(f"{mode}/{case}: answer or citations differ from the reference")
        elif fact is not None:
            failures.append(f"{mode}/{case}: published a fact without an answer outcome")
    if seen != expected:
        raise ValueError(f"Missing workflow rows: {sorted(expected - seen)}")

    by_mode = {}
    for mode, cases in samples.items():
        status = Counter(row["outcome"] for row in cases)
        agents = [row["navigation"] for row in cases if row["navigation"] is not None]
        stages: dict[str, list[float]] = {}
        for row in cases:
            for event in row["events"]:
                stages.setdefault(event["stage"], []).append(event["elapsed_ms"])
        by_mode[mode] = {
            "cases": len(cases), "outcomes": dict(status),
            "planner_calls": sum(agent["model_calls"] for agent in agents),
            "tool_calls": sum(agent["tool_calls"] for agent in agents),
            "known_tokens": sum(agent["known_tokens"] for agent in agents),
            "known_usd_micros": sum(agent["known_usd_micros"] for agent in agents),
            "cases_with_unknown_usage": sum(not agent["usage_complete"] for agent in agents),
            "read_escalations": sum(row["final_verification"] is not None for row in cases),
            "rescues": [
                row["id"] for row in cases if row["final_verification"] and row["outcome"] == "answer"
            ],
            "elapsed_p50_ms": statistics.median(row["elapsed_ms"] for row in cases) if cases else None,
            "stage_p50_ms": {name: statistics.median(times) for name, times in stages.items()},
        }
    return {"run": manifest, "by_mode": by_mode, "failures": failures}, failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="?", type=Path)
    parser.add_argument("--gold", type=Path,
                        default=Path(__file__).with_name("fixtures") / "workflow_gold.json")
    args = parser.parse_args()
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    if args.results is None:
        report, failures = evaluate(sys.stdin, gold)
    else:
        with args.results.open(encoding="utf-8-sig") as stream:
            report, failures = evaluate(stream, gold)
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
