"""Compare descriptions with the frozen concept ranking without rerouting queries."""

import argparse
import hashlib
import json
from pathlib import Path

from examples.evaluate_concept_hypothesis_a import _rank
from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_scope553d1 import _decode
from examples.run_concept_hypothesis_a import ENRICHMENT_EXPERIMENT, EXPERIMENT, _matches


ARMS = ("catalog", "enriched")


def _rankings(row: dict) -> dict:
    return {name: {key: value for key, value in arm.items() if key != "added_ms"}
            for name, arm in row["arms"].items()}


def _recall(cases: list[dict], cut: int) -> dict:
    hits = {
        arm: {row["evaluation"]["id"] for row in cases
              if (rank := row["evaluation"]["ranks"][arm]) is not None and rank <= cut}
        for arm in ARMS
    }
    return {"n": len(cases), "catalog": len(hits["catalog"]), "enriched": len(hits["enriched"]),
            "gained": sorted(hits["enriched"] - hits["catalog"]), "lost": sorted(hits["catalog"] - hits["enriched"])}


def audit(raw: bytes, frozen: bytes) -> tuple[dict, list[dict]]:
    new, baseline = _decode(raw), _decode(frozen)
    if (not new or not baseline or baseline[0].get("schema") != f"{EXPERIMENT}-audit"
            or not _matches(new[0], {
                "schema": ENRICHMENT_EXPERIMENT, "planner_calls": 0, "known_usd_micros": 0,
                **{key: baseline[0][key] for key in ("corpus_sha256", "source_sha256", "d2_sha256", "lead_ratio", "min_lead_terms")},
            })):
        raise ValueError("Expected matched description-ranking and baseline audit traces")
    output = [new[0] | {
        "schema": f"{ENRICHMENT_EXPERIMENT}-audit", "ranking_sha256": hashlib.sha256(raw).hexdigest(),
        "baseline_sha256": hashlib.sha256(frozen).hexdigest(), "gold_sha256": baseline[0]["gold_sha256"],
    }]
    cases = []
    for row, prior in zip(new[1:], baseline[1:], strict=True):
        if row["type"] == "manifest":
            keys = ("type", "document_id", "snapshot_sha256", "questions_sha256", "case_ids")
            if not _matches(row, {key: prior[key] for key in keys}):
                raise ValueError("Unexpected document in enrichment replay")
            described = set(row["described_concepts"])
            basis = row["description_basis"]
            output.append(row)
            continue
        keys = ("type", "id", "question", "scope", "eligible")
        if not _matches(row, {key: prior[key] for key in keys}):
            raise ValueError("Unexpected case in enrichment replay")
        rankings = _rankings(row)
        enriched = rankings.pop("enriched", None)
        if (rankings != _rankings(prior) or row["eligible"] != (enriched is not None)
                or (enriched is not None and not described and enriched != rankings["catalog"])):
            raise ValueError(f"Unexpected difference from frozen ranking on {row['id']}")
        previous_score = prior["evaluation"]
        expected = previous_score["expected_concept"]
        ranks = previous_score["ranks"].copy()
        if enriched is not None:
            ranks["enriched"] = _rank(enriched["ranking"], expected)
        scored = row | {"evaluation": previous_score | {
            "ranks": ranks, "reference_concept_described": expected in described, "description_basis": basis,
        }}
        output.append(scored)
        cases.append(scored)

    eligible = [row for row in cases if row["eligible"]]
    targets = [row for row in eligible if row["evaluation"]["target"]]
    groups = {
        "target": targets,
        "target_described": [row for row in targets if row["evaluation"]["reference_concept_described"]],
        "eligible_answerable": [row for row in eligible if row["evaluation"]["expected_outcome"] == "answer"],
    }
    summary = {name: {f"recall_at_{cut}": _recall(rows, cut) for cut in (1, 3)} for name, rows in groups.items()}
    summary.update({
        "cases": len(cases), "eligible": len(eligible),
        "controls": {
            outcome: {
                "eligible": sum(row["evaluation"]["expected_outcome"] == outcome for row in eligible),
                "strong_leads": {arm: [row["evaluation"]["id"] for row in eligible
                                      if row["evaluation"]["expected_outcome"] == outcome and row["arms"][arm]["leader"]]
                                 for arm in ARMS},
            } for outcome in ("clarify", "abstain")
        },
        "ranking_ms": {arm: summarize_ms([row["arms"][arm]["added_ms"] for row in eligible]) for arm in ARMS},
        "index_build_ms": {key: summarize_ms([row[key] for row in new if row["type"] == "manifest"])
                           for key in ("index_ms", "enriched_index_ms")},
    })
    return summary, output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranking", type=Path)
    parser.add_argument("baseline_audit", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summary, rows = audit(args.ranking.read_bytes(), args.baseline_audit.read_bytes())
    args.output.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
