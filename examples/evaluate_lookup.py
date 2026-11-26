"""Compare saved run output with the offline example's reference answers."""

import argparse
import json
import sys
from collections.abc import Iterable
from pathlib import Path


def evaluate(lines: Iterable[str], expected: dict) -> list[str]:
    seen: set[str] = set()
    problems: list[str] = []
    for line in lines:
        record = json.loads(line)
        case_id = record["id"]
        if case_id in seen:
            problems.append(f"{case_id}: duplicate result")
            continue
        seen.add(case_id)
        if case_id not in expected:
            problems.append(f"{case_id}: unknown case")
            continue
        for field in ("steps", "fact"):
            if field not in record or record[field] != expected[case_id][field]:
                problems.append(f"{case_id}: {field} differs from the reference")
    for case_id in sorted(expected.keys() - seen):
        problems.append(f"{case_id}: missing result")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="?", help="JSONL results, or stdin if omitted")
    args = parser.parse_args()
    gold = Path(__file__).with_name("fixtures") / "expected.json"
    expected = json.loads(gold.read_text(encoding="utf-8"))
    if args.results is None:
        problems = evaluate(sys.stdin, expected)
    else:
        with args.results.open(encoding="utf-8") as results:
            problems = evaluate(results, expected)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(f"{len(expected)}/{len(expected)} offline lookup cases matched the reference.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
