"""Audit section and joint ranks separately against the frozen references."""

import argparse
import hashlib
import json
from pathlib import Path

from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_scope553d1 import _decode
from examples.run_concept_hypothesis_a import _matches, conservative_rank
from examples.run_scope54 import SCOPE54
from examples.run_scope_hierarchy import EXPERIMENT, SECTION_CUT


ARMS = ("flat", "hierarchical")


def _hits(rows: list[dict], field: str, cut: int, *, arms: tuple[str, str] = ARMS) -> dict:
    ids = {
        arm: {row["evaluation"]["id"] for row in rows
              if (rank := row["evaluation"]["ranks"][arm][field]) is not None and rank <= cut}
        for arm in arms
    }
    before, after = arms
    return {
        "n": len(rows), before: len(ids[before]), after: len(ids[after]),
        "gained": sorted(ids[after] - ids[before]), "lost": sorted(ids[before] - ids[after]),
    }


def _verify_shortlist(arms: dict) -> None:
    flat, tree = (arms[arm] for arm in ARMS)
    subset = set(tree["shortlisted_sections"])
    if (not subset <= set(flat["shortlisted_sections"])
            or tree["eligible_pairs"] > flat["eligible_pairs"]
            or tree["ranking"] != [hit for hit in flat["ranking"] if hit["section"] in subset]):
        raise ValueError("Hierarchical ranking must preserve the flat scores of shortlisted pairs")


def audit(raw: bytes, raw_baseline: bytes, raw_gold: bytes) -> tuple[dict, list[dict]]:
    current, frozen = _decode(raw), _decode(raw_baseline)
    if (not current or not frozen
            or frozen[0].get("schema") != "aegis-frozen-concept-intent-audit-v1"
            or frozen[0].get("gold_sha256") != hashlib.sha256(raw_gold).hexdigest()
            or not _matches(current[0], {
                "type": "collection", "schema": EXPERIMENT, "corpus_sha256": frozen[0]["corpus_sha256"],
                "d2_sha256": frozen[0]["d2_trace_sha256"], "section_cut": SECTION_CUT,
                "api_calls": 0, "known_usd_micros": 0,
            })):
        raise ValueError("Expected paired hierarchy ranking and frozen D.2 references")
    gold = json.loads(raw_gold)
    output = [current[0] | {
        "schema": f"{EXPERIMENT}-audit", "ranking_sha256": hashlib.sha256(raw).hexdigest(),
        "d2_audit_sha256": hashlib.sha256(raw_baseline).hexdigest(), "gold_sha256": frozen[0]["gold_sha256"],
    }]
    eligible = []
    for row, prior in zip(current[1:], frozen[1:], strict=True):
        if row["type"] == "manifest":
            if row != prior:
                raise ValueError("Document provenance mismatch")
            document = row["document_id"]
            output.append(row)
            continue
        if not _matches(row, {name: prior[name] for name in ("type", "id", "question", "scope")}):
            raise ValueError("Ranking case does not match D.2")
        expected = gold[document][row["id"]]
        section, concept = expected["scope"]["section"], expected["scope"]["concept"]
        is_eligible = {name for name, value in row["scope"].items() if value is None} == {"section", "concept"}
        if is_eligible != row["eligible"] or set(row["arms"]) != (set(ARMS) if is_eligible else set()):
            raise ValueError("Unexpected eligibility for case")
        ranks = {}
        if is_eligible:
            _verify_shortlist(row["arms"])
            for arm, values in row["arms"].items():
                scores = {(hit["section"], hit["concept"]): hit["score"] for hit in values["ranking"]}
                ranks[arm] = {"section": conservative_rank(values["sections"], section),
                              "pair": conservative_rank(scores, (section, concept))}
        observation = row | {"evaluation": {
            "id": prior["evaluation"]["id"], "expected_outcome": expected["outcome"],
            "expected_section": section, "expected_concept": concept,
            "d2_decision": prior["evaluation"]["outcome"], "ranks": ranks,
        }}
        output.append(observation)
        if is_eligible:
            eligible.append(observation)
    answerable = [row for row in eligible if row["evaluation"]["expected_outcome"] == "answer"]
    summary = {
        "cases": len(current) - sum(row["type"] == "manifest" for row in current) - 1, "eligible": len(eligible),
        "answerable": {name: {f"recall_at_{cut}": _hits(answerable, name, cut) for cut in (1, 3)}
                       for name in ("section", "pair")},
        "pairs_shortlisted": {arm: sum(row["arms"][arm]["eligible_pairs"] for row in eligible) for arm in ARMS},
        "ranking_ms": {arm: summarize_ms([row["arms"][arm]["ranking_ms"] for row in eligible]) for arm in ARMS},
        "index_build_ms": summarize_ms([row["index_ms"] for row in eligible if row["index_ms"] is not None]),
        "controls": {},
    }
    for outcome in ("clarify", "abstain"):
        controls = [row for row in eligible if row["evaluation"]["expected_outcome"] == outcome]
        summary["controls"][outcome] = {"n": len(controls), "strong_leads": {
            arm: [row["evaluation"]["id"] for row in controls if row["arms"][arm]["leader"] is not None]
            for arm in ARMS
        }}
    return summary, output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranking", type=Path)
    parser.add_argument("d2_audit", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gold", type=Path, default=SCOPE54 / "gold.json")
    args = parser.parse_args()
    summary, trace = audit(args.ranking.read_bytes(), args.d2_audit.read_bytes(), args.gold.read_bytes())
    args.output.write_text("".join(json.dumps(row) + "\n" for row in trace), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
