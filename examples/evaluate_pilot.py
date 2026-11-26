"""Evaluate all systems against one set of reference facts outside inference."""

import argparse
import json
import math
import statistics
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path


def correct(row: dict, gold: dict, manifest: dict) -> bool:
    if row["outcome"] != gold["outcome"]:
        return False
    fact = row["fact"]
    if row["outcome"] != "answer":
        return fact is None
    if fact is None or fact["unit"] != gold["unit"]:
        return False
    try:
        value = Decimal(fact["value"])
        if not value.is_finite() or abs(value - Decimal(gold["value"])) > Decimal(gold["tolerance"]):
            return False
        valid = {tuple(address) for address in gold["citations"]}
        spans = fact["citations"]
        return bool(spans) and all(
            span["snapshot_sha256"] == manifest["snapshot_sha256"]
            and span["document_id"] == manifest["document_id"]
            and tuple(span["address"][axis] for axis in ("page", "line", "column")) in valid
            and Decimal(span["text"]) == value for span in spans
        )
    except (InvalidOperation, TypeError):
        return False


def _latency(values: list[float]) -> dict:
    values = sorted(values)
    return {
        "n": len(values),
        "p50": statistics.median(values) if values else None,
        "p95": values[math.ceil(len(values) * 0.95) - 1] if values else None,
    }


def evaluate(records: list[dict], gold: dict) -> dict:
    if len(records) < 2 or records[0].get("type") != "manifest" or records[-1].get("type") != "ledger":
        raise ValueError("Expected a complete pilot trace with manifest and final ledger")
    manifest, *rows, final_ledger = records
    if manifest["stage"] != "pilot" or set(gold) != set(manifest["cases"]):
        raise ValueError("The selected labels do not match this pilot")
    by_key = {(row["mode"], row["id"]): row for row in rows if row.get("type") == "lookup"}
    expected = {(mode, case) for mode in manifest["modes"] for case in gold}
    if by_key.keys() != expected or len(rows) != len(expected):
        raise ValueError("Duplicate, missing or unexpected pilot rows")
    verdicts = {key: correct(row, gold[key[1]], manifest) for key, row in by_key.items()}
    report = {}
    for mode in manifest["modes"]:
        cases = [by_key[mode, case] for case in manifest["cases"]]
        opened = [row for row in cases if row["final_verification"] is not None]
        outcomes = Counter(row["outcome"] for row in cases)
        calls = [call for row in cases for call in row["calls"]]
        confirmed = sum(c["confirmed_micros"] or 0 for c in calls)
        pending = sum((c["reserved_micros"] or 0) for c in calls if c["confirmed_micros"] is None)
        wrong = [row["id"] for row in cases if not verdicts[mode, row["id"]]]
        correct_answers = sum(
            row["outcome"] == "answer" and verdicts[mode, row["id"]] for row in cases
        )
        stages: dict[str, list[float]] = {}
        for row in cases:
            for event in row["events"]:
                stages.setdefault(event["stage"], []).append(event["elapsed_ms"])
        report[mode] = {
            "attempted": len(cases), "outcomes": dict(outcomes),
            "correct": len(cases) - len(wrong), "correct_answers": correct_answers,
            "answerable": sum(value["outcome"] == "answer" for value in gold.values()),
            "coverage": outcomes["answer"] / len(cases),
            "answer_precision": correct_answers / outcomes["answer"] if outcomes["answer"] else None,
            "correct_abstentions": sum(
                row["outcome"] == "abstain" and verdicts[mode, row["id"]] for row in cases
            ),
            "false_abstentions": [
                row["id"] for row in cases
                if row["outcome"] == "abstain" and gold[row["id"]]["outcome"] == "answer"
            ],
            "incorrect_answers": [r["id"] for r in cases if r["outcome"] == "answer" and r["id"] in wrong],
            "incorrect_cases": wrong,
            "read_escalations": len(opened),
            "provider_calls_reserved": sum(c["reservation"] is not None for c in calls),
            "preflight_counts": sum(c["count_ms"] is not None for c in calls),
            "call_statuses": dict(Counter(c["status"] for c in calls)),
            "tokens": {key: sum(c[key] or 0 for c in calls) for key in (
                "input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens",
            )},
            "api_confirmed_micros": confirmed, "api_pending_micros": pending,
            "confirmed_micros_per_attempt": confirmed / len(cases),
            "confirmed_micros_per_correct_answer": confirmed / correct_answers if correct_answers else None,
            "elapsed_ms": _latency([row["elapsed_ms"] for row in cases]),
            "stage_ms": {name: _latency(values) for name, values in stages.items()},
            "provider_response_ms": _latency([c["response_ms"] for c in calls if c["response_ms"] is not None]),
            "provider_count_ms": _latency([c["count_ms"] for c in calls if c["count_ms"] is not None]),
        }
    paired = {}
    if "hybrid" in report:
        for mode in (mode for mode in report if mode != "hybrid"):
            gained = [case for case in gold if verdicts[mode, case] and not verdicts["hybrid", case]]
            lost = [case for case in gold if verdicts["hybrid", case] and not verdicts[mode, case]]
            paired[mode] = {
                "gains": gained, "losses": lost,
                "read_rescues": [case for case in gained if by_key[mode, case]["final_verification"]],
            }
    opening = manifest["opening_ledger"]
    reconciliation = {
        "confirmed_delta_micros": final_ledger["confirmed_micros"] - opening["confirmed_micros"],
        "pending_delta_micros": final_ledger["pending_micros"] - opening["pending_micros"],
        "reserves_delta": final_ledger["reserved_calls"] - opening["reserved_calls"],
    }
    reconciliation["matches_trace"] = reconciliation == {
        "confirmed_delta_micros": sum(m["api_confirmed_micros"] for m in report.values()),
        "pending_delta_micros": sum(m["api_pending_micros"] for m in report.values()),
        "reserves_delta": sum(m["provider_calls_reserved"] for m in report.values()),
    }
    return {
        "manifest": manifest, "by_mode": report, "vs_hybrid": paired,
        "ledger": final_ledger, "reconciliation": reconciliation,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--gold", type=Path,
                        default=Path(__file__).with_name("fixtures") / "treasury_pilot_gold.json")
    args = parser.parse_args()
    gold = json.loads(args.gold.read_bytes())
    records = [json.loads(line) for line in args.results.read_text(encoding="utf-8-sig").splitlines()]
    print(json.dumps(evaluate(records, gold), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
