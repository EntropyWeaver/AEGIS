"""Score retrieved citation coordinates against separately loaded annotations."""

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path


def addresses(items: Iterable[dict]) -> list[tuple[int, int, int]]:
    return [(item["page"], item["line"], item["column"]) for item in items]


def summarize_ms(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "p50": None, "p95": None}
    return {
        "n": len(values), "p50": statistics.median(values),
        "p95": sorted(values)[math.ceil(0.95 * len(values)) - 1],
    }


def evaluate(lines: Iterable[str], gold: dict) -> dict:
    records = iter(lines)
    manifest = json.loads(next(records, "{}"))
    if manifest.get("type") != "manifest":
        raise ValueError("Expected a manifest as the first JSONL record")
    rows = {}
    for line in records:
        row = json.loads(line)
        key = (row["mode"], row["repeat"], row["id"])
        if key in rows:
            raise ValueError(f"Duplicate lookup: {key}")
        rows[key] = row
    expected = {
        (mode, repeat, case)
        for mode in manifest["modes"]
        for repeat in range(1, manifest["repeats"] + 1)
        for case in gold
    }
    if rows.keys() != expected:
        raise ValueError(f"Unexpected/missing lookup keys: {sorted(rows.keys() ^ expected)}")

    per_mode = {}
    seed_hits: dict[str, set[tuple[int, str]]] = {}
    for mode in manifest["modes"]:
        metrics: list[tuple[float, float, bool]] = []
        route_counts: Counter = Counter()
        first_search_ms = None
        timing: dict[str, list[float]] = {
            name: [] for name in (
                "retrieval_ms", "bm25_ms", "bge_ms", "fusion_ms", "packing_ms", "gate_and_route_ms",
            )
        }
        correct_routes = correct_values = emitted_values = 0
        value_errors = []
        seed_hits[mode] = set()
        for (row_mode, repeat, case), row in rows.items():
            if row_mode != mode:
                continue
            reference = gold[case]
            search = row["search"]
            seeds = addresses(search["seeds"])
            packed = set(addresses(span["address"] for span in search["citations"]))
            required = {tuple(address) for address in reference["required"]}
            if required:
                first_rank = next((i for i, address in enumerate(seeds, 1) if address in required), None)
                if first_rank is not None:
                    seed_hits[mode].add((repeat, case))
                metrics.append((
                    len(required.intersection(seeds)) / len(required),
                    1 / first_rank if first_rank else 0.0,
                    required.issubset(packed),
                ))
            route = row["decision"]["route"]
            route_counts[route] += 1
            correct_routes += route == reference["route"]
            value = row["authorized_value"]
            if value is not None:
                emitted_values += 1
                expected_value = reference["value"]
                if expected_value is not None and Decimal(value) == Decimal(expected_value):
                    correct_values += 1
                else:
                    value_errors.append({"id": case, "repeat": repeat, "value": value})
            if row["first_search"]:
                first_search_ms = search["retrieval_ms"]
            elif search["packing_ms"] is not None:
                for name in timing.keys() - {"gate_and_route_ms"}:
                    if search[name] is not None:
                        timing[name].append(search[name])
                timing["gate_and_route_ms"].append(row["gate_and_route_ms"])

        n = len(metrics)
        per_mode[mode] = {
            "annotated_samples": n,
            "recall_at_k": sum(item[0] for item in metrics) / n if n else None,
            "mrr_at_k": sum(item[1] for item in metrics) / n if n else None,
            "full_evidence_in_packet": sum(item[2] for item in metrics) / n if n else None,
            "routes": dict(route_counts),
            "expected_routes": correct_routes,
            "authorized_values": emitted_values,
            "correct_authorized_values": correct_values,
            "incorrect_authorized_values": value_errors,
            "first_search_ms": first_search_ms,
            "warm_ms": {name: summarize_ms(values) for name, values in timing.items()},
        }
    comparisons = {}
    if "hybrid" in seed_hits:
        for baseline in ("bm25", "bge"):
            if baseline in seed_hits:
                comparisons[baseline] = {
                    "hybrid_only_hits": sorted(seed_hits["hybrid"] - seed_hits[baseline]),
                    "baseline_only_hits": sorted(seed_hits[baseline] - seed_hits["hybrid"]),
                }
    return {"run": manifest, "by_mode": per_mode, "paired_seed_hits": comparisons}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="?", help="JSONL output, or stdin if omitted")
    parser.add_argument(
        "--gold", type=Path, default=Path(__file__).with_name("fixtures") / "retrieval_gold.json",
    )
    args = parser.parse_args()
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    if args.results is None:
        result = evaluate(sys.stdin, gold)
    else:
        with args.results.open(encoding="utf-8-sig") as stream:
            result = evaluate(stream, gold)
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(any(mode["incorrect_authorized_values"] for mode in result["by_mode"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
