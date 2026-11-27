"""Explain observed 5.4 failures without replaying retrieval or changing its scorer."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from aegis.workflow import TextStrategy
from examples.evaluate_routing_pairs import _OPERATIONAL_STOPS
from examples.evaluate_scope54 import evaluate_text_scope
from examples.run_scope54 import SCOPE54


_RETRIEVAL_STAGES = {"hybrid", "scope", "read", "agentic_rag"}
_STOPS = _OPERATIONAL_STOPS | {
    "scope_packet_limit", "hybrid_error", "planner_missing", "planner_error", "tool_error", "unknown_usage",
}


def _route(run: dict) -> list[tuple[str, str | None]]:
    return [(event["stage"], event["detail"]) for event in run["events"]]


def _scope_differences(expected: dict, run: dict) -> list[dict]:
    resolution = {item["field"]: item for item in run["resolution"]}
    differences = []
    for field, value in expected.items():
        inferred = run["scope"][field]
        if inferred == value:
            continue
        detail = resolution.get(field, {})
        candidates = detail.get("candidates")
        differences.append({
            "field": field, "expected": value, "inferred": inferred, "basis": detail.get("basis"),
            "observed_candidates": candidates,
            "expected_candidate_present": value in candidates if candidates is not None and value is not None else None,
        })
    return differences


def _divergence(correct: bool, label: dict, run: dict, differences: list[dict],
                retrieval_reached: bool, expected_citation_retrieved: bool | None) -> dict | None:
    if correct:
        return None
    if differences:
        unresolved = [field for field in differences if field["inferred"] is None]
        observed = set()
        if any(field["inferred"] is not None for field in differences):
            observed.add("scope_mismatch")
        for field in unresolved:
            if field["basis"] == "unsupported_expression":
                observed.add("unsupported_expression")
            elif field["expected_candidate_present"] is True:
                observed.add("scope_candidate_unselected")
            elif field["expected_candidate_present"] is False:
                observed.add("scope_not_found")
            else:
                observed.add("unknown")
        priority = ("unsupported_expression", "scope_mismatch", "scope_not_found", "scope_candidate_unselected", "unknown")
        primary, *secondary = [category for category in priority if category in observed]
        return {"stage": "scope_resolution", "primary": primary, "secondary": secondary}
    if run["reason"] in _STOPS:
        return {"stage": "routing_or_execution", "primary": "operational_stop", "secondary": []}
    if label["outcome"] == "answer" and retrieval_reached and expected_citation_retrieved is False:
        return {"stage": "retrieval", "primary": "retrieval_failure", "secondary": []}
    return {"stage": None, "primary": "unknown", "secondary": []}


def _address(span: dict) -> tuple[int, int, int]:
    address = span["address"]
    return address["page"], address["line"], address["column"]


def _citation_observations(label: dict, manifest: dict, run: dict, retrieval_reached: bool) -> tuple[bool | None, list]:
    expected = {tuple(address) for address in label.get("citations", ())}
    if not expected or not retrieval_reached:
        return None, []
    packets = {"final_evidence": run["evidence"]}
    for name in ("hybrid", "scope_packet", "navigation"):
        if run.get(name) is not None:
            packets[name] = run[name]["citations"]
    matches = [
        name for name, spans in packets.items() if any(
            _address(span) in expected and span["document_id"] == manifest["document_id"]
            and span["snapshot_sha256"] == manifest["snapshot_sha256"] for span in spans
        )
    ]
    # A historical trace may lack the earlier packets even when the stage ran.
    captured_packets = "hybrid" in run and "scope_packet" in run
    return (bool(matches) if matches or captured_packets else None), matches


def _audit_run(case: dict, label: dict, manifest: dict, run: dict, strategy: str, trace_line: int) -> dict:
    path = _route(run)
    retrieval_reached = bool({stage for stage, _ in path} & _RETRIEVAL_STAGES)
    citation_retrieved, citation_packets = _citation_observations(label, manifest, run, retrieval_reached)
    differences = _scope_differences(label["scope"], run)
    correct = case["correct"][strategy]
    navigation = run["navigation"]
    return {
        "type": "audit", "case_id": case["id"], "document_id": manifest["document_id"],
        "group": case["group"], "strategy": strategy, "trace_line": trace_line,
        "correct": correct, "grounded_for_inferred_scope": case["grounded"][strategy],
        "first_divergence": _divergence(correct, label, run, differences, retrieval_reached, citation_retrieved),
        "scope_differences": differences,
        "retrieval_reached": retrieval_reached, "read_reached": any(stage == "read" for stage, _ in path),
        "expected_citation_retrieved": citation_retrieved,
        "packets_with_expected_citation": citation_packets,
        "usage": {
            "model_calls": navigation["model_calls"] if navigation else 0,
            "tool_calls": navigation["tool_calls"] if navigation else 0,
            "known_tokens": navigation["known_tokens"] if navigation else 0,
            "known_usd_micros": navigation["known_usd_micros"] if navigation else 0,
            "complete": navigation["usage_complete"] if navigation else True,
            "elapsed_ms": run["elapsed_ms"],
        },
        "reference": label, "run": run,
    }


def _answer_signature(run: dict) -> tuple | None:
    fact = run["fact"]
    if fact is None:
        return None
    return (
        fact["value"], fact["unit"],
        frozenset((span["document_id"], span["snapshot_sha256"], _address(span), span["text"])
                  for span in fact["citations"]),
    )


def _pairwise(by_case: dict[str, dict]) -> list[dict]:
    comparisons = []
    for first, second in combinations(TextStrategy, 2):
        differences = defaultdict(list)
        for case_id, runs in by_case.items():
            a, b = runs[first], runs[second]
            if a["correct"] != b["correct"]:
                winner = first if a["correct"] else second
                differences[f"correct_only_in_{winner}"].append(case_id)
            left, right = a["run"], b["run"]
            if left["outcome"] != right["outcome"]:
                differences["outcome"].append(case_id)
            if left["reason"] != right["reason"]:
                differences["reason"].append(case_id)
            if _answer_signature(left) != _answer_signature(right):
                differences["answer_or_citations"].append(case_id)
            left_path, right_path = _route(left), _route(right)
            if [stage for stage, _ in left_path] != [stage for stage, _ in right_path]:
                differences["stages"].append(case_id)
            if left_path != right_path:
                differences["observed_path"].append(case_id)
        comparisons.append({
            "strategies": [first, second],
            **{key: differences[key] for key in (
                f"correct_only_in_{first}", f"correct_only_in_{second}", "outcome", "reason",
                "answer_or_citations", "stages", "observed_path",
            )},
        })
    return comparisons


def audit_text_scope(records: list[dict], corpus_path: Path, gold: dict) -> tuple[dict, list[dict]]:
    evaluation = evaluate_text_scope(records, corpus_path, gold)
    scored = {case["id"]: case for case in evaluation["cases"]}
    by_case: dict[str, dict] = {}
    manifest = None
    for line, row in enumerate(records[1:], start=2):
        if row["type"] == "manifest":
            manifest = row
        else:
            assert manifest is not None  # The baseline evaluator validated the sequence.
            label = gold[manifest["document_id"]][row["id"]]
            case = scored[f"{manifest['document_id']}/{row['id']}"]
            by_case[case["id"]] = {
                strategy: _audit_run(case, label, manifest, row["runs"][strategy], strategy, line)
                for strategy in TextStrategy
            }
    by_strategy = {}
    for strategy in TextStrategy:
        rows = [arms[strategy] for arms in by_case.values()]
        failures = [row for row in rows if not row["correct"]]
        answerable = [row for row in failures if row["reference"]["outcome"] == "answer"]
        by_strategy[strategy] = {
            "correct": len(rows) - len(failures),
            "observed_outcomes": dict(Counter(row["run"]["outcome"] for row in rows)),
            "failure_categories": dict(Counter(row["first_divergence"]["primary"] for row in failures)),
            "answerable_failure_categories": dict(Counter(row["first_divergence"]["primary"] for row in answerable)),
            "answerable_failure_outcomes": dict(Counter(row["run"]["outcome"] for row in answerable)),
            "answerable_failures": [row["case_id"] for row in answerable],
            "answerable_failures_before_retrieval": sum(not row["retrieval_reached"] for row in answerable),
            "mismatched_fields_in_answerable_failures": dict(Counter(
                diff["field"] for row in answerable for diff in row["scope_differences"]
            )),
            "answerable_failure_resolution_bases": dict(Counter(
                diff["basis"] for row in answerable for diff in row["scope_differences"]
            )),
            "model_calls": sum(row["usage"]["model_calls"] for row in rows),
            "read_stages": sum(row["read_reached"] for row in rows),
        }
    return {
        "cases": len(by_case), "by_strategy": by_strategy, "pairwise": _pairwise(by_case),
    }, [run for arms in by_case.values() for run in arms.values()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    parser.add_argument("--baseline-ref", help="Baseline revision used for the input trace")
    parser.add_argument("--summary", type=Path, help="Write aggregate and pairwise results as JSON")
    args = parser.parse_args()
    raw_trace = args.trace.read_bytes()
    raw_gold = args.gold.read_bytes()
    records = [json.loads(line) for line in raw_trace.decode("utf-8-sig").splitlines()]
    summary, audit = audit_text_scope(records, args.corpus, json.loads(raw_gold))
    manifest = {
        "type": "audit_manifest", "schema": "aegis-scope-forensics-v1",
        "baseline_ref": args.baseline_ref, "source_trace_sha256": hashlib.sha256(raw_trace).hexdigest(),
        "gold_sha256": hashlib.sha256(raw_gold).hexdigest(), "collection": records[0],
        "documents": [row for row in records if row["type"] == "manifest"],
        "cases": summary["cases"], "executions": len(audit),
    }
    if args.summary:
        args.summary.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest))
    for row in audit:
        print(json.dumps(row))


if __name__ == "__main__":
    main()
