"""Replay frozen D.2 with one additional proposal for a genuinely omitted section."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter_ns

from aegis.evidence import DocumentSnapshot, EvidenceSpan, QuerySpec, verify_lookup
from aegis.scope_resolution import ResolutionBasis, ScopeResolution, ScopeResolver
from examples.build_section_source import SCHEMA, SECTION_SOURCE, SNAPSHOT
from examples.evaluate_retrieval_audit import correct, outcome, repaired
from examples.run_lookup import load_snapshot
from examples.run_retrieval_audit import coordinate
from examples.run_scope54 import SCOPE54, load_corpus, load_questions


FROZEN_AUDIT = "84bdda1964195468f88dde1a067e355cfdf71e0521d29706c0b869abf79b1df1"
FROZEN_D2 = "77f521e820ce448b739fafae3076ca6611ce7c69e45ed0911f75728373faedd5"
FROZEN_GOLD = "bbe104843f3d055d5bb72d190fb266d0eb395ea9ec6759b5ec73bbea01f7d4f5"
FROZEN_SOURCE = "a4c87f03820851ac8eb39da9fb99076fcc25a98afa50960ae35a5ef36b070c97"


def frozen_rows(path: Path, digest: str) -> list[dict]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Unexpected frozen input: {path}")
    return [json.loads(line) for line in raw.splitlines()]


def load_section_source(snapshot: DocumentSnapshot) -> dict[str, str]:
    if snapshot.document_id != "cpython-http":
        return {}
    raw = SECTION_SOURCE.read_bytes()
    record = json.loads(raw)
    source = json.loads(SNAPSHOT.read_bytes())["source"]
    if (hashlib.sha256(raw).hexdigest() != FROZEN_SOURCE or record["schema"] != SCHEMA
            or record["snapshot_sha256"] != snapshot.sha256
            or record["payload_sha256"] != source["payload_sha256"]):
        raise ValueError("Section metadata does not match the frozen source and snapshot")
    return record["sections"]


def infer_section(
    resolution: ScopeResolution, snapshot: DocumentSnapshot, packet: tuple[EvidenceSpan, ...],
    *, complete: bool, source_sections: dict[str, str],
) -> dict:
    scope = resolution.spec.scope
    trace = {"eligible": scope.missing_fields() == ("section",), "candidates": [],
             "proposal": None, "support": None, "packet": [], "missing_from_packet": [],
             "gate": None, "answer": None}
    if not trace["eligible"]:
        return trace | {"reason": "ineligible_scope"}
    fields = {field.field: field for field in resolution.fields}
    if fields["section"].basis is not ResolutionBasis.MISSING:
        return trace | {"reason": "section_resolver_veto"}
    if fields["concept"].basis is not ResolutionBasis.MENTION:
        return trace | {"reason": "concept_not_anchored"}

    # Partial cells are kept. An unlabeled row can still hide conflicting evidence.
    constraints = {name: value for name, value in asdict(scope).items() if name != "section"}
    compatible = tuple(cell for cell in snapshot.cells if all(
        getattr(cell.scope, key) in (value, None) for key, value in constraints.items()
    ))
    candidates = sorted({cell.scope.section for cell in compatible if cell.scope.section is not None})
    trace["candidates"] = candidates
    if len(candidates) != 1:
        return trace | {"reason": "multiple_sections" if candidates else "no_compatible_section"}

    section, = candidates
    trace["proposal"] = section
    proposed = replace(scope, section=section)
    addresses = {cell.address for cell in compatible}
    spans = tuple(span for span in packet if span.address in addresses)
    missing = addresses - {span.address for span in spans}
    trace["packet"] = [asdict(span) for span in spans]
    trace["missing_from_packet"] = [coordinate(address) for address in sorted(missing)]

    documented = source_sections.get(scope.concept)
    if documented is not None and documented != section:
        return trace | {"reason": "section_conflicts_with_source"}
    if documented is not None:
        trace["support"] = "source_structure"
    elif complete:
        trace["support"] = "complete_catalog"
    else:
        return trace | {"reason": "uniqueness_unproven"}
    if missing:
        return trace | {"reason": "incomplete_evidence_packet"}
    gate = verify_lookup(QuerySpec(proposed), snapshot, spans)
    trace["gate"] = {"status": gate.status, "reasons": gate.reasons}
    if gate.plan is None:
        return trace | {"reason": "verifier_rejected"}
    trace["answer"] = {
        "outcome": "answer", "reason": "evidence_verified", "scope": asdict(proposed),
        "fact": {"value": str(gate.plan.value), "unit": proposed.unit,
                 "citations": [asdict(span) for span in gate.plan.citations]},
    }
    return trace | {"reason": "verified"}


def replay(audit: list[dict], corpus_path: Path):
    corpus, corpus_hash = load_corpus(corpus_path)
    if audit[0]["corpus_sha256"] != corpus_hash:
        raise ValueError("Audit and corpus differ")
    original = {(row["document"], row["id"]): row for row in audit if row["type"] == "case"}
    manifests = {row["document_id"]: row for row in audit if row["type"] == "manifest"}
    for document in corpus["documents"]:
        doc_id = document["id"]
        snapshot = load_snapshot(corpus_path.parent / document["document"])
        resolver = ScopeResolver(snapshot)
        source_sections = load_section_source(snapshot)
        questions, questions_hash = load_questions(corpus_path.parent / document["questions"])
        manifest = manifests[doc_id]
        if (manifest["snapshot_sha256"] != snapshot.sha256
                or manifest["questions_sha256"] != questions_hash
                or manifest["scope_complete"] != document["scope_complete"]):
            raise ValueError(f"Unexpected snapshot or questions for {doc_id}")
        by_address = {coordinate(cell.address): cell.address for cell in snapshot.cells}
        for case in questions:
            row = original.pop((doc_id, case["id"]))
            question = case["text"]
            resolution = resolver.resolve(question)
            if (question != row["question"] or asdict(resolution.spec.scope) != row["scope"]
                    or json.loads(json.dumps([asdict(field) for field in resolution.fields])) != row["resolution"]):
                raise ValueError(f"Inference differs from the audit for {doc_id}/{case['id']}")
            d2 = repaired(row, outcome(row, "scoped_read"))
            bge = row["forced"]["arms"]["bge"]["citations"]
            packet = tuple(snapshot.cite(by_address[address]) for address in bge)
            start = perf_counter_ns()
            trial = infer_section(resolution, snapshot, packet,
                                  complete=document["scope_complete"], source_sections=source_sections)
            if trial["eligible"] and d2["outcome"] != "clarify":
                raise ValueError(f"Expected D.2 clarification for {doc_id}/{case['id']}")
            yield {
                "document": doc_id, "id": case["id"], "question": question, "baseline": d2, "trial": trial,
                "elapsed_ms": (perf_counter_ns() - start) / 1_000_000,
            }
    if original:
        raise ValueError("Unexpected cases in the frozen audit")


def assess(rows: list[dict], prior: list[dict], gold: dict, corpus_path: Path) -> tuple[dict, list[dict]]:
    corpus, _ = load_corpus(corpus_path)
    snapshots = {doc["id"]: load_snapshot(corpus_path.parent / doc["document"]) for doc in corpus["documents"]}
    original = {row["evaluation"]["id"]: row for row in prior if row["type"] == "case"}
    summaries = []
    for row in rows:
        doc, case = row["document"], row["id"]
        label = gold[doc][case]
        snapshot = snapshots[doc]
        manifest = {"document_id": doc, "snapshot_sha256": snapshot.sha256}
        baseline = row["baseline"]
        trial = row["trial"]
        result = trial["answer"] or baseline
        before = correct(baseline, label, manifest, snapshot)
        after = correct(result, label, manifest, snapshot)
        historical = original.pop(f"{doc}/{case}")
        verdict = historical["evaluation"]
        if (before != verdict["correct"] or baseline["outcome"] != verdict["outcome"]
                or row["question"] != historical["question"]):
            raise ValueError(f"Baseline differs from D.2 for {doc}/{case}")
        expected_citations = {tuple(address) for address in label.get("citations", ())}
        packet_hit = any(
            (span["address"]["page"], span["address"]["line"], span["address"]["column"]) in expected_citations
            for span in trial["packet"]
        )
        target = label["outcome"] == "answer" and trial["eligible"]
        proposal_correct = trial["proposal"] == label["scope"]["section"] if target else None
        summaries.append({
            "document": doc, "id": case, "question": row["question"], "expected": label["outcome"],
            "eligible": trial["eligible"], "candidates": trial["candidates"], "proposed": trial["proposal"],
            "proposal_correct": proposal_correct,
            "reference_in_packet": packet_hit if target else None, "support": trial["support"],
            "packet_coordinates": [f"{span['address']['page']}/{span['address']['line']}/{span['address']['column']}"
                                   for span in trial["packet"]],
            "gate": trial["gate"]["status"] if trial["gate"] else None,
            "verified": trial["answer"] is not None, "reason": trial["reason"], "baseline": baseline["outcome"],
            "result": result["outcome"], "value": result["fact"]["value"] if result["fact"] else None,
            "baseline_correct": before, "correct": after,
        })
    if original or len(summaries) != sum(map(len, gold.values())):
        raise ValueError("Expected all frozen D.2 cases")
    eligible = [case for case in summaries if case["eligible"]]
    wrong_answers = [f"{case['document']}/{case['id']}" for case in summaries
                     if case["verified"] and not case["correct"]]
    losses = [f"{case['document']}/{case['id']}" for case in summaries
              if case["baseline_correct"] and not case["correct"]]
    controls = [case for case in summaries if case["expected"] != "answer"]
    rescues = [f"{case['document']}/{case['id']}" for case in eligible
               if case["verified"] and case["correct"] and not case["baseline_correct"]]
    control_answers = [f"{case['document']}/{case['id']}" for case in controls if case["verified"]]
    decisions = {name: dict(Counter(case[field] for case in summaries))
                 for name, field in (("d2", "baseline"), ("trial", "result"))}
    return {
        "acceptance": bool(rescues) and not (wrong_answers or losses or control_answers),
        "baseline_files_sha256": {"audit": FROZEN_AUDIT, "d2": FROZEN_D2, "gold": FROZEN_GOLD},
        "cases": len(summaries), "eligible": len(eligible),
        "eligible_answerable": sum(case["expected"] == "answer" for case in eligible),
        "eligible_controls": sum(case["expected"] != "answer" for case in eligible),
        "correct_proposals": sum(case["proposal_correct"] is True for case in eligible),
        "reference_in_trial_packet": sum(case["reference_in_packet"] is True for case in eligible),
        "verified_rescues": rescues,
        "correct_decisions": {"d2": sum(case["baseline_correct"] for case in summaries),
                              "trial": sum(case["correct"] for case in summaries)},
        "correct_answers": {"d2": sum(case["baseline_correct"] and case["expected"] == "answer"
                                      for case in summaries),
                            "trial": sum(case["correct"] and case["expected"] == "answer"
                                         for case in summaries)},
        "new_incorrect_answers": wrong_answers, "lost_correct_decisions": losses,
        "control_answers": control_answers,
        "decisions": decisions,
        "eligible_stops": dict(Counter(case["reason"] for case in eligible)),
        "api_calls": 0,
    }, summaries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("d2", type=Path)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--cases-csv", type=Path, required=True)
    args = parser.parse_args()
    corpus = SCOPE54 / "manifest.json"
    rows = list(replay(frozen_rows(args.audit, FROZEN_AUDIT), corpus))
    with args.trace.open("w", encoding="utf-8") as output:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=output)

    gold = (SCOPE54 / "gold.json").read_bytes()
    if hashlib.sha256(gold).hexdigest() != FROZEN_GOLD:
        raise ValueError("Expected the frozen reference annotations")
    metrics, cases = assess(rows, frozen_rows(args.d2, FROZEN_D2), json.loads(gold), corpus)
    with args.cases_csv.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(cases[0]))
        writer.writeheader()
        writer.writerows(cases)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
