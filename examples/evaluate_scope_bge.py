"""Compare paired BM25 and BGE ranks with the frozen hierarchy audit."""

import argparse
import hashlib
import json
from pathlib import Path

from aegis.bge import BGE_MODEL, BGE_REVISION
from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_scope553d1 import _decode
from examples.evaluate_scope_hierarchy import _hits
from examples.run_concept_hypothesis_a import _matches, conservative_rank
from examples.run_scope_hierarchy import DENSE_EXPERIMENT, EXPERIMENT


ARMS = ("flat", "bge")


def audit(raw: bytes, frozen: bytes) -> tuple[dict, list[dict]]:
    current, baseline = _decode(raw), _decode(frozen)
    if not current or not baseline or baseline[0].get("schema") != f"{EXPERIMENT}-audit":
        raise ValueError("Expected the frozen section-ranking audit")
    header = current[0]
    if not _matches(header, {
        "type": "collection", "schema": DENSE_EXPERIMENT, "encoder": f"{BGE_MODEL}@{BGE_REVISION}",
        "api_calls": 0, "known_usd_micros": 0,
        **{key: baseline[0][key] for key in ("corpus_sha256", "d2_sha256", "min_lead_terms", "lead_ratio")},
    }):
        raise ValueError("BGE trace does not match the frozen inputs")
    output = [header | {
        "schema": f"{DENSE_EXPERIMENT}-audit", "ranking_sha256": hashlib.sha256(raw).hexdigest(),
        "baseline_sha256": hashlib.sha256(frozen).hexdigest(), "gold_sha256": baseline[0]["gold_sha256"],
    }]
    eligible = []
    for row, original in zip(current[1:], baseline[1:], strict=True):
        if row["type"] == "manifest":
            if row != original:
                raise ValueError("Document provenance mismatch")
            output.append(row)
            continue
        if not _matches(row, {key: original[key] for key in ("type", "id", "question", "scope", "eligible")}):
            raise ValueError("BGE case does not match the baseline")
        if set(row["arms"]) != (set(ARMS) if row["eligible"] else set()):
            raise ValueError("Unexpected BGE eligibility")
        expected = original["evaluation"]
        ranks = {}
        if row["eligible"]:
            flat, bge = (row["arms"][arm] for arm in ARMS)
            frozen_flat = original["arms"]["flat"]
            if {key: value for key, value in flat.items() if key != "ranking_ms"} != {
                key: value for key, value in frozen_flat.items() if key != "ranking_ms"
            }:
                raise ValueError(f"Flat ranking changed at {row['id']}")
            scores = {(item["section"], item["concept"]): item["score"] for item in bge["ranking"]}
            required = {(item["section"], item["concept"]) for item in flat["ranking"]}
            if (len(scores) != len(bge["ranking"]) or len(scores) != bge["eligible_pairs"]
                    or bge["eligible_pairs"] != flat["eligible_pairs"] or not required <= scores.keys()
                    or set(bge["sections"]) != set(flat["shortlisted_sections"])):
                raise ValueError(f"BGE did not rank exactly one score per pair at {row['id']}")
            section, concept = expected["expected_section"], expected["expected_concept"]
            ranks = {"flat": expected["ranks"]["flat"], "bge": {
                "section": conservative_rank(bge["sections"], section),
                "pair": conservative_rank(scores, (section, concept)),
            }}
        scored = row | {"evaluation": expected | {"ranks": ranks}}
        output.append(scored)
        if row["eligible"]:
            eligible.append(scored)

    answerable = [row for row in eligible if row["evaluation"]["expected_outcome"] == "answer"]
    summary = {
        "cases": sum(row["type"] == "case" for row in current), "eligible": len(eligible),
        "answerable": {field: {f"recall_at_{cut}": _hits(answerable, field, cut, arms=ARMS) for cut in (1, 3)}
                       for field in ("section", "pair")},
        "ranking_ms": {arm: summarize_ms([row["arms"][arm]["ranking_ms"] for row in eligible]) for arm in ARMS},
        "index_build_ms": {field: summarize_ms([row[field] for row in eligible if row.get(field) is not None])
                           for field in ("index_ms", "bge_index_ms")},
        "model_load_ms": header.get("model_load_ms"),
        "controls": {},
    }
    for outcome in ("clarify", "abstain"):
        cohort = [row for row in eligible if row["evaluation"]["expected_outcome"] == outcome]
        summary["controls"][outcome] = {
            "n": len(cohort),
            "with_ranked_candidates": {arm: sum(bool(row["arms"][arm]["ranking"]) for row in cohort) for arm in ARMS},
        }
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
