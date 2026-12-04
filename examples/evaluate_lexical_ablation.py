"""Score the fixed-packet D.2 ablations after the inference trace is frozen."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from examples.evaluate_retrieval_audit import correct
from examples.run_lexical_ablation import ARMS, BANK, QUESTION_SHA, sha
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus
from examples.verify_d2_control import MANIFEST as CONTROL_MANIFEST, verify_control

GOLD_SHA = "31e8658a202bff742dd2b97f17a8ae1c288f9177bc0dd889a3bea51ccdee4736"
EVIDENCE_FIELDS = ("concept", "unit", "section", "entity", "period", "value_kind")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def base_factor(unit):
    if not unit:
        return None
    match = re.fullmatch(r"10\^([+-]?\d+) (km|kg)", unit)
    return int(match[1]) if match else 0


def score(row, label, snap, arm):
    output = row["arms"][arm]["output"]
    observed, expected = output["outcome"], label["outcome"]
    if expected == "answer" or row["group"] == "historical":
        manifest = {"document_id": snap.document_id, "snapshot_sha256": snap.sha256}
        return correct(output, label, manifest, snap)
    # The new negative bank fixes the needed decision. Annotated parse fields
    # are scored separately, since some requests are intentionally incomplete.
    return observed == expected


def packet_has_reference(row, label):
    coords = {"/".join(str(v) for v in loc) for loc in label.get("citations", [])}
    return (
        bool(coords.intersection(row["packets"]["bge"]["citations"]))
        if coords
        else None
    )


def summarize(rows, arm):
    selected = [row for row in rows if row["arm"] == arm]
    good = [row for row in selected if row["correct"]]
    return {
        "cases": len(selected),
        "correct": len(good),
        "verified_answers": sum(row["answer_verified"] for row in good),
        "decisions": dict(Counter(row["outcome"] for row in selected)),
        "newly_correct": [row["case"] for row in good if not row["baseline_correct"]],
        "rescued_answers": [
            row["case"]
            for row in good
            if row["answer_verified"] and not row["baseline_correct"]
        ],
        "lost_correct": [
            row["case"]
            for row in selected
            if row["baseline_correct"] and not row["correct"]
        ],
        "lost_verified_answers": [
            row["case"]
            for row in selected
            if row["baseline_correct"]
            and row["expected"] == "answer"
            and not row["correct"]
        ],
        "new_wrong_answers": [
            row["case"] for row in selected if row["new_wrong_answer"]
        ],
        "new_wrong_units": [row["case"] for row in selected if row["new_wrong_unit"]],
        "new_wrong_concepts": [
            row["case"] for row in selected if row["new_wrong_concept"]
        ],
        "fields_corrected": dict(
            Counter(k for row in selected for k in row["corrected_fields"])
        ),
        "fields_damaged": dict(
            Counter(k for row in selected for k in row["damaged_fields"])
        ),
        "ambiguous_repairs": sum(
            row["repair_reason"] == "competing_concepts" for row in selected
        ),
        "intent_rejections": sum(
            row["repair_reason"] == "intent_rejected" for row in selected
        ),
        "proposals": sum(row["concept_proposal"] is not None for row in selected),
        "correct_proposals": sum(row["proposal_matches"] is True for row in selected),
        "repair_reasons": dict(Counter(row["repair_reason"] for row in selected)),
    }


def audit_variant(row, label, snap, arm, correct_arms):
    base = row["arms"]["d2"]["output"]
    arm_data = row["arms"][arm]
    prediction = arm_data["output"]
    expected = label["scope"]
    a, b = base["scope"], prediction["scope"]
    corrected = [
        k
        for k in EVIDENCE_FIELDS
        if k in expected and a[k] != expected[k] and b[k] == expected[k]
    ]
    damaged = [
        k
        for k in EVIDENCE_FIELDS
        if k in expected and a[k] == expected[k] and b[k] != expected[k]
    ]
    new_answer = (
        prediction["outcome"] == "answer"
        and any(
            prediction[field] != base[field] for field in ("outcome", "fact", "scope")
        )
        and not correct_arms[arm]
    )
    repair = arm_data["repair"]
    return {
        "case": f'{row["document"]}/{row["id"]}',
        "group": row["group"],
        "arm": arm,
        "question": row["question"],
        "expected": label["outcome"],
        "outcome": prediction["outcome"],
        "baseline_outcome": base["outcome"],
        "correct": correct_arms[arm],
        "baseline_correct": correct_arms["d2"],
        "answer_verified": prediction["outcome"] == "answer" and correct_arms[arm],
        "new_wrong_answer": new_answer,
        "new_wrong_unit": new_answer
        and "unit" in expected
        and b["unit"] != expected["unit"],
        "new_wrong_concept": new_answer
        and expected.get("concept") is not None
        and b["concept"] != expected["concept"],
        "expected_unit": expected.get("unit"),
        "observed_unit": b["unit"],
        "baseline_unit": a["unit"],
        "scale_exponent_expected": base_factor(expected.get("unit")),
        "scale_exponent_observed": base_factor(b["unit"]),
        "expected_concept": expected.get("concept"),
        "observed_concept": b["concept"],
        "baseline_concept": a["concept"],
        "value": prediction["fact"]["value"] if prediction["fact"] else None,
        "corrected_fields": corrected,
        "damaged_fields": damaged,
        "reference_in_fixed_bge": packet_has_reference(row, label),
        "concept_proposal": repair["proposal"],
        "proposal_matches": (
            repair["proposal"] == expected["concept"]
            if repair["proposal"] and expected.get("concept")
            else None
        ),
        "repair_reason": repair["reason"],
        "repair_intent": (repair.get("intent") or {}).get("reason"),
        "candidates": repair["candidates"],
        "reason": prediction["reason"],
    }


def morphology_summary(rows, arm):
    groups = {}
    for typ in ("concept", "unit"):
        controls = [r for r in rows if r["type"] == "morphology" and r["field"] == typ]
        hits = 0
        for control in controls:
            forms = control["arms"][arm]
            canonical = control["observations"][control["singular"]]["field_result"][
                "value"
            ]
            hits += sum(
                forms[form]["field_result"]["value"] == canonical for form in forms
            )
        groups[typ] = {"canonical_forms": hits, "forms": 2 * len(controls)}
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inference", type=Path)
    parser.add_argument("--control-evaluated", type=Path, required=True)
    parser.add_argument("--control", type=Path, default=CONTROL_MANIFEST)
    parser.add_argument("--gold", type=Path, default=BANK / "gold.json")
    parser.add_argument("--questions", type=Path, default=BANK / "questions.json")
    parser.add_argument("--cases", type=Path, required=True)
    args = parser.parse_args()
    control_data = read_jsonl(args.control_evaluated)
    verified = verify_control(control_data, json.loads(args.control.read_bytes()))
    corpus, _ = load_corpus(SCOPE54 / "manifest.json")
    snapshots = {
        doc["id"]: load_snapshot(SCOPE54 / doc["document"])
        for doc in corpus["documents"]
    }
    historical = {(row["document"], row["id"]): row for row in verified}
    if (
        sha(args.gold.read_bytes()) != GOLD_SHA
        or sha(args.questions.read_bytes()) != QUESTION_SHA
    ):
        raise ValueError("The fixed evaluation bank changed")
    gold = json.loads(args.gold.read_bytes())
    questions = {
        (row["document"], row["id"]): row
        for row in json.loads(args.questions.read_bytes())["cases"]
    }
    data = read_jsonl(args.inference)
    if data[0]["question_sha256"] != QUESTION_SHA:
        raise ValueError("Inference did not use the fixed bank")
    cases = []
    observed = set()
    for row in (r for r in data if r.get("type") == "case"):
        key = (row["document"], row["id"])
        snap = snapshots[row["document"]]
        if (
            key in observed
            or row["snapshot_sha256"] != snap.sha256
            or set(row["arms"]) != set(ARMS)
        ):
            raise ValueError(f"Unpaired case: {key}")
        observed.add(key)
        historic = historical.get(key) if row["group"] == "historical" else None
        label = historic["evaluation"]["reference"] if historic else gold[key[1]]
        flags = {arm: score(row, label, snap, arm) for arm in ARMS}
        if historic is not None:
            e = historic["evaluation"]
            if (
                row["question"] != historic["question"]
                or row["arms"]["d2"]["output"] != e["outputs"]["d2"]
                or flags["d2"] != e["correct"]["d2"]
                or any(
                    row["packets"][a]["citations"]
                    != historic["forced"]["arms"][a]["citations"]
                    for a in ("bge", "hybrid")
                )
            ):
                raise ValueError(f"Baseline or packets changed: {key}")
        elif any(row[k] != questions[key][k] for k in ("question", "group")):
            raise ValueError(f"Bank question or cohort changed: {key}")
        for arm in ARMS:
            graded = audit_variant(row, label, snap, arm, flags)
            graded["historical_answer_loss"] = bool(
                historic and label["outcome"] == "answer" and not flags["d2"]
            )
            cases.append(graded)
    if observed != set(historical) | set(questions):
        raise ValueError("Missing or unexpected cases")
    groups = {
        group: [row for row in cases if row["group"] == group]
        for group in dict.fromkeys(row["group"] for row in cases)
    }
    groups["natural_all"] = [
        row for row in cases if row["group"].startswith("natural_")
    ]
    groups["historical_answer_losses_44"] = [
        row for row in cases if row["historical_answer_loss"]
    ]
    assert len(groups["historical_answer_losses_44"]) == 44 * len(ARMS)

    scopes = {arm: morphology_summary(data, arm) for arm in ARMS}
    overview = {
        group: {arm: summarize(rows, arm) for arm in ARMS}
        for group, rows in groups.items()
    }
    acceptance = {}
    for arm in ARMS[1:]:
        primary = overview["historical"][arm]
        natural = overview["natural_all"][arm]
        directed = overview["directed"][arm]
        field_probes = {
            "concept_inflection": scopes[arm]["concept"]["canonical_forms"]
            == scopes[arm]["concept"]["forms"],
            "explicit_scale": all(
                r["observed_unit"] == r["expected_unit"]
                for r in groups["directed"]
                if r["arm"] == arm
                and re.search(r"-(words|caret|superscript|unscaled)$", r["case"])
            ),
            "one_shared_term": True,
        }[arm]
        net = (
            len(primary["rescued_answers"])
            + len(natural["rescued_answers"])
            - len(primary["lost_verified_answers"])
            - len(natural["lost_verified_answers"])
        )
        losses = [c for g in (primary, natural, directed) for c in g["lost_correct"]]
        wrong = [
            c for g in (primary, natural, directed) for c in g["new_wrong_answers"]
        ]
        acceptance[arm] = {
            "net_verified_rescues_historical_and_natural": net,
            "directed_canonical": field_probes,
            "lost_correct": losses,
            "new_wrong_answers": wrong,
            "passes": net > 0 and field_probes and not losses and not wrong,
        }

    with args.cases.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=cases[0].keys())
        writer.writeheader()
        for row in cases:
            writer.writerow(
                {
                    k: (
                        json.dumps(v, ensure_ascii=False)
                        if isinstance(v, (list, dict))
                        else v
                    )
                    for k, v in row.items()
                }
            )
    raw = args.inference.read_bytes()
    print(
        json.dumps(
            {
                "acceptance": acceptance,
                "cohorts": overview,
                "morphology_probes": scopes,
                "inference_sha256": hashlib.sha256(raw).hexdigest(),
                "control_semantic_sha256": json.loads(args.control.read_bytes())[
                    "semantic_outputs_sha256"
                ],
                "questions_sha256": QUESTION_SHA,
                "gold_sha256": GOLD_SHA,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
