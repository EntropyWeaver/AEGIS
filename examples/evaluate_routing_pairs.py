"""Score observed routing alternatives against labels held outside the runner."""

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

from examples.evaluate_pilot import correct


_BUDGET_STOPS = {
    "agent_budget_unavailable", "budget_exhausted", "read_budget_unavailable", "deadline",
    "resource_limit", "call_limit", "tool_limit", "evidence_limit",
}
_OPERATIONAL_STOPS = _BUDGET_STOPS | {"unobserved_citation", "invalid_tool", "invalid_provenance"}


def _rate(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator, "denominator": denominator,
        "rate": numerator / denominator if denominator else None,
    }


def _score(arm: dict | None, label: dict, manifest: dict) -> bool | None:
    if arm is None:
        return None
    return arm["reason"] not in _OPERATIONAL_STOPS and correct(arm, label, manifest)


def _summary(rows: list[dict], verdicts: list[bool | None]) -> dict:
    observed = [(row, verdict) for row, verdict in zip(rows, verdicts, strict=True)
                if row is not None and verdict is not None]
    times = sorted(row["elapsed_ms"] for row, _ in observed)
    answers = [(row, verdict) for row, verdict in observed if row["outcome"] == "answer"]
    correct_answers = sum(verdict for _, verdict in answers)
    nav = [row["navigation"] for row, _ in observed if row.get("navigation")]
    cost = sum(agent["known_usd_micros"] for agent in nav)
    return {
        "correct": _rate(sum(verdict for _, verdict in observed), len(observed)),
        "coverage": _rate(len(answers), len(observed)),
        "selective_risk": _rate(len(answers) - correct_answers, len(answers)),
        "planner_calls": sum(agent["model_calls"] for agent in nav),
        "known_usd_micros": cost,
        "unknown_usage_runs": sum(not agent["usage_complete"] for agent in nav),
        "known_usd_micros_per_correct_answer": cost / correct_answers if correct_answers else None,
        "latency_ms": {
            "n": len(times), "p50": statistics.median(times) if times else None,
            **{f"p{p}": times[math.ceil(len(times) * p / 100) - 1] if times else None for p in (95, 99)},
        },
    }


def evaluate(records: list[dict], gold: dict) -> dict:
    if not records or records[0].get("schema") != "aegis-routing-pairs-v1":
        raise ValueError("Expected a routing-pairs manifest")
    manifest, *rows = records
    by_id = {row["id"]: row for row in rows if row.get("type") == "pair"}
    if len(rows) != len(by_id) or set(by_id) != set(gold) or list(by_id) != manifest["cases"]:
        raise ValueError("Unexpected, missing or duplicate pairs or labels")
    arms = ("hybrid", "expanded", "with_read", "adaptive")
    comparators = manifest["comparators"]
    scored: dict[str, list[bool | None]] = {name: [] for name in (*arms, *comparators)}
    results: dict[str, list] = {name: [] for name in scored}
    eligible, opportunities, rescue_opportunities, escalations = [], [], [], []
    rescued, missed, budget_blocked, accepted_wrong, avoidable_abstentions, expandable = [], [], [], [], [], []
    unchanged, already_correct, neither_correct = [], [], []
    regret, losses, cases = [], [], []
    for row in rows:
        tag = row["id"]
        if set(row["comparators"]) != set(comparators):
            raise ValueError(f"Unexpected comparators for {tag}")
        read = row["with_read"]
        if (read is None) != bool(row["read_unobserved"]):
            raise ValueError(f"Missing or inconsistent observation status for {tag}")
        selected_read = row["adaptive_route"] == "read"
        if row["adaptive_route"] not in ("read", "hybrid") or selected_read and read is None:
            raise ValueError(f"Invalid observed adaptive route for {tag}")
        if read is not None:
            if read["initial_verification"] != row["hybrid"]["initial_verification"]:
                raise ValueError(f"The READ branch did not share the initial gate for {tag}")
            if selected_read and row["adaptive"] != read:
                raise ValueError(f"Adaptive outcome does not match the selected branch for {tag}")

        label = gold[tag]
        verdicts = {}
        for name, arm in ({name: row[name] for name in arms} | row["comparators"]).items():
            verdict = _score(arm, label, manifest)
            verdicts[name] = verdict
            results[name].append(arm)
            scored[name].append(verdict)
        h, wide, r, a = (verdicts[name] for name in arms)
        answerable = label["outcome"] == "answer"
        if answerable and not h:
            eligible.append(tag)
            if a:
                rescued.append(tag)
            if wide:
                expandable.append(tag)
            if r:
                rescue_opportunities.append(tag)
        if not h and r:
            opportunities.append(tag)
            if not selected_read:
                missed.append(tag)
                if row["adaptive"]["reason"] in _BUDGET_STOPS:
                    budget_blocked.append(tag)
                elif row["adaptive"]["outcome"] == "answer":
                    accepted_wrong.append(tag)
                elif row["adaptive"]["outcome"] == "abstain":
                    avoidable_abstentions.append(tag)
        if selected_read:
            escalations.append(tag)
            if h or not r:
                unchanged.append(tag)
                (already_correct if h else neither_correct).append(tag)
        if h and not a:
            losses.append(tag)
        if r is not None:
            regret.append(int(bool(h or r)) - int(bool(a)))
        cases.append({
            "id": tag, "expected_outcome": label["outcome"], "correct": verdicts,
            "adaptive_route": row["adaptive_route"], "read_unobserved": row["read_unobserved"],
            "outcomes": {name: row[name]["outcome"] if row[name] else None for name in arms},
            "reasons": {name: row[name]["reason"] if row[name] else None for name in arms},
        })
    return {
        "manifest": manifest,
        "by_arm": {name: _summary(results[name], scored[name]) for name in results},
        "routing": {
            "rescue_rate": _rate(len(rescued), len(eligible)),
            "missed_escalation_rate": _rate(len(missed), len(opportunities)),
            "read_opportunity_capture_rate": _rate(len(opportunities) - len(missed), len(opportunities)),
            "read_observation_rate": _rate(len(regret), len(cases)),
            "escalation_without_gain_rate": _rate(len(unchanged), len(escalations)),
            "routing_regret_quality": _rate(sum(regret), len(regret)),
            "read_unobserved": {c["id"]: c["read_unobserved"] for c in cases if c["read_unobserved"]},
            "rescued": rescued, "observed_rescue_opportunities": rescue_opportunities,
            "observed_corrective_opportunities": opportunities,
            "missed": missed, "missed_due_to_budget": budget_blocked,
            "missed_with_incorrect_answer": accepted_wrong, "missed_with_avoidable_abstention": avoidable_abstentions,
            "expanded_hybrid_rescues": expandable, "losses_vs_hybrid": losses,
            "escalated_but_hybrid_was_correct": already_correct, "escalated_but_neither_correct": neither_correct,
        },
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="?", type=Path)
    parser.add_argument("--gold", type=Path,
                        default=Path(__file__).with_name("fixtures") / "routing_pairs_gold.json")
    args = parser.parse_args()
    gold = json.loads(args.gold.read_bytes())
    raw = args.results.read_text(encoding="utf-8-sig") if args.results else sys.stdin.read()
    print(json.dumps(evaluate([json.loads(line) for line in raw.splitlines()], gold), indent=2))


if __name__ == "__main__":
    main()
