"""Evaluate scoped recovery and absence decisions against external references."""

import argparse
import hashlib
import json
from itertools import groupby
from pathlib import Path

from examples.evaluate_routing_pairs import _rate, _score, _summary
from examples.run_dev52 import load_corpus
from examples.run_lookup import load_snapshot
from examples.run_scope53 import ARMS, SCOPE53


def _observe_case(row: dict, label: dict, manifest: dict) -> dict:
    runs = row["runs"]
    if runs.keys() != {"narrow", *ARMS}:
        raise ValueError(f"Unexpected arms for {row['id']}")
    correct = {
        name: arm["reason"] != "scope_packet_limit" and _score(arm, label, manifest)
        for name, arm in runs.items()
    }
    return {
        "id": f"{manifest['document_id']}/{row['id']}", "tag": label["tag"],
        "expected_outcome": label["outcome"], "runs": runs, "correct": correct,
    }


def _opened(run: dict) -> bool:
    return bool(run["navigation"] and run["navigation"]["model_calls"])


def _report(cases: list[dict]) -> dict:
    observed = {}
    misses = {case["id"] for case in cases if case["expected_outcome"] == "answer"
              and not case["correct"]["narrow"]}
    for arm in ("narrow", *ARMS):
        runs = [case["runs"][arm] for case in cases]
        verdicts = [case["correct"][arm] for case in cases]
        summary = _summary(runs, verdicts)
        rescued = [case["id"] for case in cases if case["id"] in misses and case["correct"][arm]]
        observed[arm] = {
            **summary, "escalations": sum(_opened(run) for run in runs),
            "rescue_rate": _rate(len(rescued), len(misses)), "rescued": rescued,
            "regret_vs_observed_arms": _rate(
                sum(any(case["correct"].values()) and not case["correct"][arm] for case in cases),
                len(cases),
            ),
        }
    return observed


def _scope_diagnostics(cases: list[dict]) -> dict:
    def status(case: dict) -> str | None:
        packet = case["runs"]["scope_read"].get("scope_packet")
        return packet["status"] if packet else None

    avoided, added, missed_read, no_gain, unresolved = [], [], [], [], []
    absences, false_absences, conflicts, losses, gains = [], [], [], [], []
    for case in cases:
        tag, runs, correct = case["id"], case["runs"], case["correct"]
        baseline, scoped = runs["narrow_read"], runs["scope_read"]
        if _opened(baseline) and not _opened(scoped):
            avoided.append(tag)
            if correct["narrow_read"] and not correct["scope_read"]:
                missed_read.append(tag)
        if _opened(scoped):
            if not _opened(baseline):
                added.append(tag)
            if correct["scope_only"] or not correct["scope_read"]:
                no_gain.append(tag)
        if scoped["reason"] == "absent_from_snapshot":
            absences.append(tag)
            if case["tag"] != "absent":
                false_absences.append(tag)
        if status(case) in ("empty", "scope_packet_limit"):
            unresolved.append(tag)
        if correct["narrow_read"] and not correct["scope_read"]:
            losses.append(tag)
        if correct["scope_read"] and not correct["narrow_read"]:
            gains.append(tag)
        if runs["narrow"]["outcome"] == "answer" and scoped["reason"] == "conflicting_evidence":
            conflicts.append(tag)
    return {
        "read_avoided": avoided, "read_added": added, "missed_corrective_read": missed_read,
        "escalations_without_gain": no_gain, "confirmed_absences": absences,
        "false_absences": false_absences, "empty_or_limited": unresolved,
        "losses_vs_narrow_read": losses, "gains_vs_narrow_read": gains,
        "conflicts_after_narrow_pass": conflicts,
    }


def evaluate_scope(records: list[dict], corpus_path: Path, gold: dict) -> dict:
    corpus, digest = load_corpus(corpus_path)
    doc_ids = [doc["id"] for doc in corpus["documents"]]
    if not records:
        raise ValueError("Expected a scope-comparison trace")
    header, *rows = records
    if (header.get("schema") != "aegis-scope-comparison-v1" or header.get("type") != "collection"
            or header.get("corpus_sha256") != digest or header.get("document_ids") != doc_ids
            or header.get("split") != corpus["split"] or gold.keys() != set(doc_ids)):
        raise ValueError("Trace, corpus and gold do not match")

    groups = iter(groupby(rows, key=lambda row: row["type"] == "manifest"))
    all_cases = []
    by_document = {}
    for doc in corpus["documents"]:
        doc_id = doc["id"]
        is_manifest, entries = next(groups, (False, ()))
        manifests = list(entries)
        if not is_manifest or len(manifests) != 1:
            raise ValueError(f"Expected one manifest for {doc_id}")
        manifest = manifests[0]
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        queries = (corpus_path.parent / doc["queries"]).read_bytes()
        if (snapshot.document_id != doc_id or manifest["document_id"] != doc_id
                or manifest["snapshot_sha256"] != snapshot.sha256
                or manifest["queries_sha256"] != hashlib.sha256(queries).hexdigest()
                or manifest["scope_complete"] != doc.get("scope_complete", header["assume_complete"])):
            raise ValueError(f"Unexpected inputs for {doc_id}")
        is_manifest, entries = next(groups, (True, ()))
        cases = list(entries)
        expected_ids = [case["id"] for case in json.loads(queries)["cases"]]
        if (is_manifest or manifest["case_ids"] != expected_ids or set(expected_ids) != gold[doc_id].keys()
                or len(expected_ids) != len(gold[doc_id]) or [case["id"] for case in cases] != expected_ids
                or any(case["type"] != "case" for case in cases)):
            raise ValueError(f"Missing, duplicate or mismatched cases for {doc_id}")
        observed = [_observe_case(case, gold[doc_id][case["id"]], manifest) for case in cases]
        all_cases.extend(observed)
        by_document[doc_id] = {"manifest": manifest, "by_arm": _report(observed)}
    if next(groups, None) is not None:
        raise ValueError("Unexpected records after the end of the corpus")
    return {"manifest": header, "by_document": by_document, "by_arm": _report(all_cases),
            "scope_diagnostics": _scope_diagnostics(all_cases)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE53 / "manifest.json")
    parser.add_argument("--gold", type=Path, default=SCOPE53 / "gold.json")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.trace.read_text(encoding="utf-8-sig").splitlines()]
    gold = json.loads(args.gold.read_bytes())
    print(json.dumps(evaluate_scope(records, args.corpus, gold), indent=2))


if __name__ == "__main__":
    main()
