"""Score the four forced retrieval routes using references loaded after the replay."""

import argparse
import csv
import json
import math
import statistics
from collections import Counter
from decimal import Decimal
from pathlib import Path

from aegis.evidence import CellAddress, QuerySpec, verify_lookup
from examples.evaluate_routing_pairs import _score
from examples.evaluate_scope54 import _grounded
from examples.run_lookup import load_snapshot, parse_scope
from examples.run_read_ablation5 import ARMS, CONFIG, SCHEMA, WEIGHTS_SHA256, sha
from examples.run_scope54 import SCOPE54, load_corpus, load_questions


D2_CONTROL = Path(__file__).resolve().parents[1] / "docs" / "d2-control-cases.csv"


def key(doc, case):
    return f"{doc}/{case}"


def coordinates(items):
    return {(item["page"], item["line"], item["column"]) for item in items}


def score(row, label, snapshot):
    expected = {tuple(address) for address in label.get("citations", ())}
    packet = coordinates(row["packet"]["citations"])
    observed = coordinates(row["packet"]["observed"])
    exact_scope = row["scope"] == label["scope"]
    spec = QuerySpec(parse_scope(label["scope"]))
    if label["outcome"] == "answer":
        # Diagnostic ceiling for the fixed packet. These labels never enter a route.
        spans = tuple(snapshot.cite(CellAddress(*address)) for address in sorted(packet))
        gate = verify_lookup(spec, snapshot, spans)
        reference_support = (gate.plan is not None and gate.plan.scope.unit == label["unit"]
                             and abs(gate.plan.value - Decimal(label["value"])) <= Decimal(label["tolerance"])
                             and bool(packet & expected))
    else:
        reference_support = False
    manifest = {"document_id": snapshot.document_id, "snapshot_sha256": snapshot.sha256}
    grounded = _grounded(row, snapshot) if row["fact"] else False
    correct = (_score(row, label, manifest) and (row["outcome"] == "clarify" or exact_scope)
               and (row["outcome"] != "answer" or grounded))
    stages = row["stages"]
    nav = stages.get("navigation", {})
    dense_observations = [coordinates(item["observed"]) for item in nav.get("history", ())
                          if item["tool"]["name"] == "dense_search"]
    first = dense_observations[0] if dense_observations else set()
    any_round = set().union(*dense_observations)
    return {
        "dense_rounds": len(dense_observations), "first_dense_cite": bool(first & expected),
        "later_only_dense_cite": bool(any_round & expected) and not bool(first & expected),
        "later_only_dense_cite_packed": not bool(first & expected) and bool(any_round & packet & expected),
        "correct": bool(correct), "outcome": row["outcome"], "reason": row["reason"],
        "gate_reasons": row["gate_reasons"], "observed_gate_reasons": row["observed_gate_reasons"],
        "reference_scope_exact": exact_scope, "missing": row["missing"], "gold_cite_observed": bool(observed & expected),
        "gold_cite_packed": bool(packet & expected), "all_gold_cites_packed": bool(expected) and expected <= packet,
        "reference_support_in_packet": reference_support, "elapsed_ms": row["elapsed_ms"],
        "packet_tokens": row["packet"]["tokens"], "planner_calls": nav.get("planner_calls", 0),
        "tool_calls": nav.get("tool_calls", 0), "model_tokens": nav.get("known_tokens", 0),
        "known_usd_micros": nav.get("known_usd_micros", 0), "usage_complete": nav.get("usage_complete", True),
        "stops": {name: stage["stop"] for name, stage in stages.items()},
    }


def quantiles(values):
    values = sorted(values)
    if not values:
        return {"n": 0}
    return {"n": len(values), "p50": round(statistics.median(values), 3),
            "p95": round(values[math.ceil(0.95 * len(values)) - 1], 3)}


def aggregate(rows, arm):
    verdicts = [row["arms"][arm] for row in rows]
    metrics = {field: sum(result[field] for result in verdicts) for field in (
        "correct", "gold_cite_observed", "gold_cite_packed", "all_gold_cites_packed", "reference_support_in_packet",
        "packet_tokens", "planner_calls", "tool_calls", "model_tokens", "known_usd_micros",
        "dense_rounds", "first_dense_cite", "later_only_dense_cite", "later_only_dense_cite_packed",
    )}
    return metrics | {
        "n": len(rows),
        "latency_ms": quantiles(result["elapsed_ms"] for result in verdicts),
        "packet_token_distribution": quantiles(result["packet_tokens"] for result in verdicts),
        "outcomes": dict(Counter(result["outcome"] for result in verdicts)),
        "verified_answers": sum(v["correct"] and v["outcome"] == "answer" for v in verdicts),
        "abstention_reasons": dict(Counter(v["reason"] for v in verdicts if v["outcome"] == "abstain")),
        "abstention_gate_reasons": dict(Counter(
            reason for v in verdicts if v["outcome"] == "abstain" for reason in v["observed_gate_reasons"])),
        "operational_stops": dict(Counter(stop for v in verdicts for stop in v["stops"].values() if stop != "complete")),
        "unknown_usage": sum(not v["usage_complete"] for v in verdicts),
        "model_tokens_per_attempt": round(metrics["model_tokens"] / len(rows), 4) if rows else None,
        "known_usd_micros_per_attempt": round(metrics["known_usd_micros"] / len(rows), 4) if rows else None,
        "wrong_answers": [row["id"] for row, v in zip(rows, verdicts, strict=True)
                          if v["outcome"] == "answer" and not v["correct"]],
    }


def compare(rows, arm):
    paired = [(row["id"], row["arms"]["hybrid"], row["arms"][arm]) for row in rows]
    gains = [case for case, b, a in paired if not b["correct"] and a["correct"]]
    losses = [case for case, b, a in paired if b["correct"] and not a["correct"]]
    rescues = [case for case, b, a in paired if not b["correct"] and a["correct"] and a["outcome"] == "answer"]
    verified_losses = [case for case, b, a in paired
                       if b["correct"] and b["outcome"] == "answer" and not a["correct"]]
    net = len(rescues) - len(verified_losses)
    extra_cost = sum(a["known_usd_micros"] - b["known_usd_micros"] for _, b, a in paired)
    return {
        "decision_gains": gains, "decision_losses": losses, "verified_rescues": rescues,
        "verified_answers_lost": verified_losses, "net_verified_rescues": net,
        "citation_gains": [case for case, b, a in paired if a["gold_cite_packed"] and not b["gold_cite_packed"]],
        "citation_losses": [case for case, b, a in paired if b["gold_cite_packed"] and not a["gold_cite_packed"]],
        "new_wrong_answers": [case for case, b, a in paired if a["outcome"] == "answer" and not a["correct"]
                              and (b["outcome"] != "answer" or b["correct"])],
        "extra_known_usd_micros": extra_cost,
        "known_usd_micros_per_net_rescue": extra_cost / net if net > 0 else None,
    }


def evaluate(replay):
    corpus_path = SCOPE54 / "manifest.json"
    corpus, digest = load_corpus(corpus_path)
    gold_path = SCOPE54 / "gold.json"
    gold = json.loads(gold_path.read_bytes())
    with D2_CONTROL.open(newline="") as stream:
        d2 = {key(item["documento"], item["id"]): item for item in csv.DictReader(stream)}
    if len(d2) != 107 or sum(item["perdida_d2_44"] == "True" for item in d2.values()) != 44:
        raise ValueError("Unexpected frozen D.2 comparison cohort")
    raw = iter(map(json.loads, replay.open()))
    header = next(raw)
    if (header["schema"], header["corpus_sha256"], tuple(header["arms"]), header["checkpoint_sha256"]) != (
        SCHEMA, digest, ARMS, WEIGHTS_SHA256
    ):
        raise ValueError("Replay and frozen inputs differ")
    rows = []
    for doc in corpus["documents"]:
        manifest = next(raw)
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, question_sha = load_questions(corpus_path.parent / doc["questions"])
        if manifest != {"type": "manifest", "doc": doc["id"], "snapshot_sha256": snapshot.sha256,
                        "questions_sha256": question_sha, "scope_complete": doc["scope_complete"]}:
            raise ValueError(f"Unexpected manifest for {doc['id']}")
        for question in questions:
            row = next(raw)
            case = key(doc["id"], question["id"])
            control = d2[case]
            label = gold[doc["id"]][question["id"]]
            arms = row["arms"]
            if (row["doc"] != doc["id"] or row["id"] != question["id"]
                    or question["text"] != control["pregunta"] or label["outcome"] != control["decision_esperada"]
                    or set(arms) != set(ARMS)):
                raise ValueError(f"Unexpected replay row for {case}")
            for run in arms.values():
                if (run["scope"] != arms["hybrid"]["scope"]
                        or run["packet"]["tokens"] > CONFIG.packet_tokens
                        or len(run["packet"]["citations"]) > CONFIG.seed_k):
                    raise ValueError(f"Changed scope or exceeded packet limits in {case}")
            rows.append({"id": case, "expected": label["outcome"],
                         "d2_loss": control["perdida_d2_44"] == "True",
                         "d2_correct": control["acierto_d2"] == "True",
                         "d2_verified_answer": control["respuesta_verificada_d2"] == "True",
                         "arms": {arm: score(arms[arm], label, snapshot) for arm in ARMS}})
    if next(raw, None) is not None or len(rows) != len(d2):
        raise ValueError("Unexpected rows at end of replay")
    groups = {
        "all": rows,
        "answerable": [row for row in rows if row["expected"] == "answer"],
        "d2_losses": [row for row in rows if row["d2_loss"]],
        "incomplete_scope": [row for row in rows if row["arms"]["hybrid"]["missing"]],
        "complete_scope": [row for row in rows if not row["arms"]["hybrid"]["missing"]],
    }
    by_group = {group: {arm: aggregate(items, arm) for arm in ARMS} for group, items in groups.items()}
    return rows, {
        "schema": SCHEMA, "replay_sha256": sha(replay), "gold_sha256": sha(gold_path),
        "d2_cases_sha256": sha(D2_CONTROL), "run": header, "groups": by_group,
        "paired_vs_hybrid": {group: {arm: compare(items, arm) for arm in ARMS[1:]}
                             for group, items in groups.items()},
        "rag_later_only_citations": [r["id"] for r in rows if r["arms"]["agentic_rag"]["later_only_dense_cite"]],
        "rag_later_only_citations_packed": [r["id"] for r in rows
                                           if r["arms"]["agentic_rag"]["later_only_dense_cite_packed"]],
        "d2_correct_lost": {arm: [r["id"] for r in rows if r["d2_correct"] and not r["arms"][arm]["correct"]]
                            for arm in ARMS},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows, summary = evaluate(args.replay)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    with (args.out / "cases.jsonl").open("w") as stream:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=stream)


if __name__ == "__main__":
    main()
