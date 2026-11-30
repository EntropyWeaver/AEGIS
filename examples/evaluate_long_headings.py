"""Score heading-first and flat rankers against separately stored section references."""

import argparse
import hashlib
import json
from math import isclose
from pathlib import Path

from aegis.bge import BGE_MODEL, BGE_REVISION
from examples.evaluate_retrieval import summarize_ms
from examples.run_concept_hypothesis_a import conservative_rank
from examples.run_long_headings import ARM_NAMES, FIXTURE, SCHEMA
from examples.run_scope_hierarchy import SECTION_CUT


def _evaluate_case(row: dict, headings: dict[str, str], title: str, expected: str) -> dict:
    arms = row["arms"]
    if set(arms) != set(ARM_NAMES):
        raise ValueError("Unexpected ranking arms")
    labels = {}
    for number in headings:
        parent = number.rpartition(".")[0]
        labels[number] = f"{parent} {headings[parent]}" if parent else title
    shortlist = arms["heading_bge"]["shortlist"]
    if shortlist != arms["heading_bm25"]["shortlist"]:
        raise ValueError("Different section shortlist between rankers")
    allowed = {number for number, parent in labels.items() if parent in shortlist}
    ranks = {}
    for ranker in ("bm25", "bge"):
        flat, hierarchy = (arms[f"{kind}_{ranker}"] for kind in ("flat", "heading"))
        flat_scores = {item["id"]: item["score"] for item in flat["ranking"]}
        filtered = {item["id"]: item["score"] for item in hierarchy["ranking"]}
        required = {number for number in flat_scores if number in allowed}
        if (flat["pairs"] != len(headings) or hierarchy["pairs"] != len(allowed)
                or len(flat_scores) != len(flat["ranking"]) or len(filtered) != len(hierarchy["ranking"])
                or not flat_scores.keys() <= headings.keys() or filtered.keys() != required
                or (ranker == "bge" and flat_scores.keys() != headings.keys())
                or any(not isclose(score, flat_scores[number], rel_tol=1e-6, abs_tol=1e-7)
                       for number, score in filtered.items())):
            raise ValueError(f"Candidate or score mismatch for {row['document']}/{row['id']}")
        ranks[f"flat_{ranker}"] = conservative_rank(flat_scores, expected)
        ranks[f"heading_{ranker}"] = conservative_rank(filtered, expected)
    return {"reference": expected, "ranks": ranks, "reference_in_shortlist": expected in allowed}


def _cohort(rows: list[dict]) -> dict:
    counts = {}
    for arm in ARM_NAMES:
        ranks = [row["evaluation"]["ranks"][arm] for row in rows]
        counts[arm] = {f"recall_at_{cut}": sum(rank is not None and rank <= cut for rank in ranks) for cut in (1, 3)}
    changes = {}
    for ranker in ("bm25", "bge"):
        for cut in (1, 3):
            before, after = (f"{kind}_{ranker}" for kind in ("flat", "heading"))
            hit_sets = []
            for arm in (before, after):
                hit_sets.append({f"{row['document']}/{row['id']}" for row in rows
                                 if (rank := row["evaluation"]["ranks"][arm]) is not None and rank <= cut})
            changes[f"{ranker}_at_{cut}"] = {"gained": sorted(hit_sets[1] - hit_sets[0]),
                                             "lost": sorted(hit_sets[0] - hit_sets[1])}
    return {"n": len(rows), "rankers": counts, "changes": changes,
            "correct_parent_shortlisted": sum(row["evaluation"]["reference_in_shortlist"] for row in rows)}


def audit(raw: bytes, raw_questions: bytes, raw_gold: bytes) -> tuple[dict, list[dict]]:
    records = iter(json.loads(line) for line in raw.splitlines())
    header = next(records)
    if any(header.get(key) != value for key, value in {
        "type": "collection", "schema": SCHEMA, "encoder": f"{BGE_MODEL}@{BGE_REVISION}",
        "questions_sha256": hashlib.sha256(raw_questions).hexdigest(), "section_cut": SECTION_CUT, "api_calls": 0,
    }.items()):
        raise ValueError("Unexpected run configuration")
    gold = json.loads(raw_gold)
    documents = json.loads(raw_questions)["documents"]
    if gold.keys() != {document["id"] for document in documents}:
        raise ValueError("Unexpected reference documents")
    scored = [header | {"schema": f"{SCHEMA}-audit", "ranking_sha256": hashlib.sha256(raw).hexdigest(),
                        "gold_sha256": hashlib.sha256(raw_gold).hexdigest()}]
    rows = []
    metadata = {}
    for document in documents:
        name = document["id"]
        manifest = next(records)
        if manifest["type"] != "document" or manifest["id"] != name or manifest["sha256"] != document["sha256"]:
            raise ValueError("Unexpected corpus manifest")
        headings = manifest["headings"]
        scored.append(manifest)
        metadata[name] = {key: manifest[key] for key in ("bytes", "words", "lexical_index_ms", "dense_index_ms")}
        metadata[name]["pairs"] = len(headings)
        if document["questions"].keys() != gold[name].keys():
            raise ValueError("Question IDs and gold do not match")
        for case, question in document["questions"].items():
            row = next(records)
            expected = gold[name][case]
            if ((row["type"], row["document"], row["id"], row["question"]) != ("query", name, case, question)
                    or (expected not in headings and expected not in {"clarify", "abstain"})):
                raise ValueError(f"Unexpected question or reference for {name}/{case}")
            result = row | {"evaluation": _evaluate_case(row, headings, document["title"], expected)}
            scored.append(result)
            rows.append(result)
    if next(records, None) is not None:
        raise ValueError("Unexpected trailing rows")
    answerable = [row for row in rows if row["evaluation"]["reference"] not in {"clarify", "abstain"}]
    return {
        "cases": len(rows), "documents": metadata, "answerable": _cohort(answerable),
        "by_document": {name: _cohort([row for row in answerable if row["document"] == name]) for name in metadata},
        "pairs": {arm: sum(row["arms"][arm]["pairs"] for row in rows) for arm in ARM_NAMES},
        "latency_ms": {arm: summarize_ms([row["arms"][arm]["elapsed_ms"] for row in rows]) for arm in ARM_NAMES},
        "controls_with_candidate": {
            kind: {arm: sum(row["evaluation"]["reference"] == kind and bool(row["arms"][arm]["ranking"]) for row in rows)
                   for arm in ARM_NAMES} for kind in ("clarify", "abstain")
        },
    }, scored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranking", type=Path)
    parser.add_argument("--questions", type=Path, default=FIXTURE / "questions.json")
    parser.add_argument("--gold", type=Path, default=FIXTURE / "gold.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summary, trace = audit(args.ranking.read_bytes(), args.questions.read_bytes(), args.gold.read_bytes())
    args.output.write_text("".join(json.dumps(row) + "\n" for row in trace), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
