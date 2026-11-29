"""Score catalog and packet rankings against references kept out of inference."""

import argparse
import hashlib
import json
from pathlib import Path

from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_scope553d1 import _decode
from examples.run_concept_hypothesis_a import EXPERIMENT, _matches, conservative_rank
from examples.run_scope54 import SCOPE54


ARMS = ("d2_overlap", "packet", "catalog")


def _rank(ranking: list[dict], expected: str) -> int | None:
    return conservative_rank({row["concept"]: row["score"] for row in ranking}, expected)


def _score_case(row: dict, d2: dict, reference: dict) -> dict:
    expected = reference["scope"]["concept"]
    differences = [name for name, value in row["scope"].items() if value != reference["scope"][name]]
    previous = d2["repair"]
    baseline = {item["concept"]: len(item["shared_terms"])
                for item in previous["candidates"] if item["shared_terms"]}
    ranks = {}
    if row["eligible"]:
        ranks["d2_overlap"] = conservative_rank(baseline, expected)
        ranks.update({arm: _rank(record["ranking"], expected) for arm, record in row["arms"].items()})
    return {
        "id": d2["evaluation"]["id"], "d2_decision": d2["evaluation"]["outcome"],
        "d2_correct": d2["evaluation"]["correct"], "d2_repair_reason": previous["reason"],
        "expected_outcome": reference["outcome"], "expected_concept": expected, "scope_differences": differences,
        "target": reference["outcome"] == "answer" and not d2["evaluation"]["correct"] and differences == ["concept"],
        "ranks": ranks,
    }


def _metrics(cases: list[dict]) -> dict:
    return {
        "n": len(cases),
        "coverage": {
            arm: {f"recall_at_{cut}": sum(
                rank <= cut for row in cases if (rank := row["evaluation"]["ranks"][arm]) is not None
            ) for cut in (1, 3)} for arm in ARMS
        },
    }


def _summarize(rows: list[dict]) -> dict:
    eligible = [row for row in rows if row["eligible"]]
    target = [row for row in eligible if row["evaluation"]["target"]]
    answerable = [row for row in eligible if row["evaluation"]["expected_outcome"] == "answer"]
    controls = [row for row in rows if row["evaluation"]["expected_outcome"] != "answer"]
    summary = {"cases": len(rows), "eligible": len(eligible), "target": _metrics(target),
               "eligible_answerable": _metrics(answerable)}
    summary["target_changes_vs_packet"] = {}
    for cut in (1, 3):
        hits = {
            arm: {row["evaluation"]["id"] for row in target
                  if (rank := row["evaluation"]["ranks"][arm]) is not None and rank <= cut}
            for arm in ("packet", "catalog")
        }
        summary["target_changes_vs_packet"][f"recall_at_{cut}"] = {
            "gained": sorted(hits["catalog"] - hits["packet"]), "lost": sorted(hits["packet"] - hits["catalog"]),
        }
    summary["controls"] = {
        outcome: {
            "n": len(cohort), "eligible": sum(row["eligible"] for row in cohort),
            "strong_leads": {arm: [row["evaluation"]["id"] for row in cohort
                                  if arm in row["arms"] and row["arms"][arm]["leader"] is not None]
                             for arm in ("packet", "catalog")},
        }
        for outcome in ("clarify", "abstain")
        if (cohort := [row for row in controls if row["evaluation"]["expected_outcome"] == outcome])
    }
    summary["ranking_ms"] = {
        arm: summarize_ms([row["arms"][arm]["added_ms"] for row in eligible]) for arm in ("packet", "catalog")
    }
    return summary


def audit(raw: bytes, frozen: bytes, raw_gold: bytes) -> tuple[dict, list[dict]]:
    records, d2 = _decode(raw), _decode(frozen)
    if not records or not d2 or not _matches(d2[0], {"schema": "aegis-frozen-concept-intent-audit-v1",
                                                   "gold_sha256": hashlib.sha256(raw_gold).hexdigest()}):
        raise ValueError("Expected the D.2 audit and its reference file")
    header = records[0]
    if not _matches(header, {
        "type": "collection", "schema": EXPERIMENT, "corpus_sha256": d2[0]["corpus_sha256"],
        "source_sha256": d2[0]["source_trace_sha256"], "d2_sha256": d2[0]["d2_trace_sha256"],
        "planner_calls": 0, "known_usd_micros": 0,
    }):
        raise ValueError("Ranking trace must use the frozen D.2 inputs")
    gold = json.loads(raw_gold)
    audited = [header | {
        "schema": f"{EXPERIMENT}-audit", "ranking_sha256": hashlib.sha256(raw).hexdigest(),
        "d2_audit_sha256": hashlib.sha256(frozen).hexdigest(), "gold_sha256": d2[0]["gold_sha256"],
    }]
    cases = []
    for row, prior in zip(records[1:], d2[1:], strict=True):
        if row.get("type") == "manifest":
            if {key: value for key, value in row.items() if key != "index_ms"} != prior:
                raise ValueError("Unexpected ranking manifest")
            document = prior["document_id"]
            audited.append(row)
            continue
        keys = ("type", "id", "question", "scope", "eligible")
        if any(row[key] != prior[key] for key in keys):
            raise ValueError("Ranking case does not match D.2")
        if set(row["arms"]) != ({"packet", "catalog"} if row["eligible"] else set()):
            raise ValueError("Unexpected ranking arms for case eligibility")
        evaluation = _score_case(row, prior, gold[document][prior["id"]])
        result = row | {"evaluation": evaluation}
        audited.append(result)
        cases.append(result)
    summary = _summarize(cases)
    summary["index_build_ms"] = summarize_ms([row["index_ms"] for row in records if row["type"] == "manifest"])
    return summary, audited


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranking", type=Path)
    parser.add_argument("d2_audit", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    args = parser.parse_args()
    summary, audited = audit(args.ranking.read_bytes(), args.d2_audit.read_bytes(), args.gold.read_bytes())
    args.output.write_text("".join(json.dumps(row) + "\n" for row in audited), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
