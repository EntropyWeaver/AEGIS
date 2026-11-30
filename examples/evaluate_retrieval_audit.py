"""Join audit-only labels after inference and compare packet, graph and decision outcomes."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from examples.evaluate_retrieval import summarize_ms
from examples.evaluate_routing_pairs import _score
from examples.evaluate_scope54 import _grounded
from examples.evaluate_scope553a import COHORTS
from examples.run_lookup import load_snapshot
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_retrieval_audit import INFLECTIONS, PROBES, coordinate


def outcome(row, arm):
    final = row["routes"][arm]["invocations"][-1]
    return {key: final[key] for key in ("outcome", "reason", "fact")} | {"scope": row["scope"]}


def repaired(row, before):
    repair = row["d2"]
    if repair["fact"]:
        return {"outcome": "answer", "fact": repair["fact"], "reason": repair["reason"],
                "scope": row["scope"] | {"concept": repair["proposal"]}}
    guard = repair.get("intent", {})
    if guard.get("outcome") == "abstain":
        return {"outcome": "abstain", "fact": None, "reason": guard["reason"],
                "scope": row["scope"] | {"concept": guard["requested_concept"]}}
    return before


def correct(result, label, manifest, snapshot):
    return bool(result["reason"] != "scope_packet_limit" and _score(result, label, manifest)
                and (result["outcome"] == "clarify" or result["scope"] == label["scope"])
                and (result["outcome"] != "answer" or _grounded(result, snapshot)))


def compare_packets(row, label, manifest):
    expected = {"/".join(map(str, addr)) for addr in label.get("citations", [])}
    if not expected <= manifest["cells"].keys():
        raise ValueError("Reference cell absent from snapshot")
    forced = row["forced"]
    # Chronological first reference in each ranking; null beyond its logged depth.
    reference = []
    for addr in sorted(expected):
        cell = manifest["cells"][addr]
        hit = next((hit for hit in forced["ranking"] if hit["cell"] == addr), None)
        reference.append({
            "cell": addr, "value": cell["value"], "scope": cell["scope"], "scores": hit,
            "lexical_overlap": sorted(set(row["bm25_tokens"]) & set(cell["tokens"])),
            "entity_eligible": forced["entity_filter"] in (None, cell["scope"]["entity"])
                               or cell["scope"]["entity"] is None,
        })
    hits = {}
    for name, packet in (forced["arms"] | forced["one_change_packets"]).items():
        if not set(packet["citations"]) <= set(packet["seeds"]) <= manifest["cells"].keys():
            raise ValueError("Packet inconsistent with its seeds or manifest")
        hits[name] = bool(expected.intersection(packet["citations"])) if expected else None
    return reference, hits


def evaluate_case(row, label, manifest, snapshot):
    outputs = {arm: outcome(row, arm) for arm in row["routes"]}
    outputs["d2"] = repaired(row, outputs["scoped_read"])
    correctness = {arm: correct(result, label, manifest, snapshot) for arm, result in outputs.items()}
    diffs = {key: {"expected": value, "inferred": row["scope"][key]}
             for key, value in label["scope"].items() if row["scope"][key] != value}
    references, hits = compare_packets(row, label, manifest)
    if correctness["d2"]:
        divergence = None
    elif diffs:
        divergence = "resolve_scope"
    else:
        divergence = "undetermined"
    return {"reference": label, "scope_differences": diffs, "outputs": outputs, "correct": correctness,
            "reference_cells": references, "packet_hits": hits, "first_observed_divergence": divergence}


def evaluate(records, raw_gold, cohorts, corpus_path):
    corpus, digest = load_corpus(corpus_path)
    header = next(records)
    if (header.get("schema") != "aegis-retrieval-node-audit-v1" or header["corpus_sha256"] != digest
            or cohorts["corpus_sha256"] != digest or hashlib.sha256(raw_gold).hexdigest() != cohorts["gold_sha256"]):
        raise ValueError("Corpus, gold or audit mismatch")
    gold = json.loads(raw_gold)
    by_doc = {doc["id"]: doc for doc in corpus["documents"]}
    questions = {}
    snapshots = {}
    for doc_id, doc in by_doc.items():
        cases, question_hash = load_questions(corpus_path.parent / doc["questions"])
        questions[doc_id] = ({q["id"]: q["text"] for q in cases}, question_hash)
        snapshots[doc_id] = load_snapshot(corpus_path.parent / doc["document"])
    seen = set()
    manifests = {}
    audited = []
    probes = set()
    inflections = {(doc, *triple) for doc, triples in INFLECTIONS.items() for triple in triples}
    for row in records:
        kind = row["type"]
        if kind == "manifest":
            doc = row["document_id"]
            if (doc in manifests or snapshots[doc].sha256 != row["snapshot_sha256"]
                    or questions[doc][1] != row["questions_sha256"]
                    or list(questions[doc][0]) != row["case_ids"]):
                raise ValueError("Unexpected document manifest")
            cells = snapshots[doc].cells
            if row["cells"].keys() != {coordinate(cell.address) for cell in cells}:
                raise ValueError("Inconsistent cell catalog")
            manifests[doc] = row
        elif kind == "case":
            doc = row["document"]
            case_id = (doc, row["id"])
            if case_id in seen or questions[doc][0][row["id"]] != row["question"]:
                raise ValueError("Duplicate or altered question")
            seen.add(case_id)
            row["evaluation"] = evaluate_case(row, gold[doc][row["id"]], manifests[doc], snapshots[doc])
        elif kind == "probe":
            if (row["document"] != "nasa-metric" or row["id"] in probes
                    or PROBES[row["id"]] != row["question"]):
                raise ValueError("Unexpected diagnostic probe")
            probes.add(row["id"])
        elif kind == "morphology":
            key = (row["document"], row["field"], row["singular"], row["plural"])
            if key not in inflections or set(row["observations"]) != {row["singular"], row["plural"]}:
                raise ValueError("Unexpected inflection control")
            inflections.remove(key)
        else:
            raise ValueError("Unknown record")
        audited.append(row)
    if (inflections or manifests.keys() != by_doc.keys() or probes != PROBES.keys()
            or seen != {(d, q) for d, labels in gold.items() for q in labels}):
        raise ValueError("Incomplete audit")
    return [header | {"gold_sha256": cohorts["gold_sha256"]}, *audited]


def summary(rows):
    cases = [r for r in rows if r["type"] == "case"]
    failures = [r for r in cases if not r["evaluation"]["correct"]["d2"]]
    answerable = [r for r in cases if r["evaluation"]["reference"]["outcome"] == "answer"]
    resolved = [r for r in cases if all(r["scope"].values())]
    keys = answerable[0]["evaluation"]["packet_hits"]
    hits = {arm: {r["document"] + "/" + r["id"] for r in answerable if r["evaluation"]["packet_hits"][arm]}
            for arm in keys}
    arms = ("bm25", "bge", "hybrid")
    metrics = {}
    for arm in keys:
        metrics[arm] = {"hit": len(hits[arm]), "gained_vs_hybrid": sorted(hits[arm] - hits["hybrid"]),
                        "lost_vs_hybrid": sorted(hits["hybrid"] - hits[arm])}
        if arm in arms:
            timings = [r["forced"]["arms"][arm]["elapsed_ms"] for r in cases]
            metrics[arm]["local_ms"] = summarize_ms(timings)
    times = defaultdict(list)
    for row in cases:
        for key, value in row["forced"]["hybrid_ms"].items():
            times[key].append(value)
    return {
        "n": len(cases), "answerable": len(answerable), "resolved_scope": len(resolved),
        "correct_decisions": {s: sum(r["evaluation"]["correct"][s] for r in cases)
                              for s in ("scoped_read", "scope_only", "d2")},
        "same_decisions_direct_scoped": sum(
            r["evaluation"]["outputs"]["scoped_read"] == r["evaluation"]["outputs"]["scope_only"] for r in cases),
        "failed_answerables": {k: sum(r["evaluation"]["reference"]["outcome"] == "answer"
                                      and r["evaluation"]["packet_hits"][k] for r in failures)
                               for k in arms},
        "first_divergence_failures": dict(Counter(r["evaluation"]["first_observed_divergence"] for r in failures)),
        "repair_stop_failed_answerables": dict(Counter(r["d2"]["reason"] for r in failures
                                                      if r["evaluation"]["reference"]["outcome"] == "answer")),
        "scoped_route_with_hybrid": sum("hybrid" in r["routes"]["scoped_read"]["invocations"][0] for r in cases),
        "packet_comparisons": metrics, "hybrid_stage_ms": {k: summarize_ms(v) for k, v in times.items()},
        "resolved_wall_ms": {s: summarize_ms([r["routes"][s]["wall_ms"] for r in resolved])
                             for s in ("scope_only", "scoped_read")},
    }


def check_frozen(rows, folder):
    filenames = {
        "AEGIS-5.5.1-auditoria.jsonl": "c72dde760c96d16c3b426068fd546ed37fb1e1caa76721f041d08da0ca09888c",
        "AEGIS-5.5.3-A-recuperacion-local.jsonl": "c763a25cfcffb99d9caf89fea196a79ebef8c2d8317d4cb74b35117b9a96f62a",
        "AEGIS-5.5.3-D2-auditoria.jsonl": "77f521e820ce448b739fafae3076ca6611ce7c69e45ed0911f75728373faedd5",
    }
    datasets = []
    for name, digest in filenames.items():
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Unexpected frozen file {name}")
        datasets.append([json.loads(line) for line in raw.splitlines()])
    baseline, source, d2 = datasets
    original = {r["case_id"]: r for r in baseline if r.get("strategy") == "scoped_read"}
    fresh_cases = (r for r in rows if r["type"] == "case")
    paired = zip(fresh_cases, (r for r in source if r["type"] == "case"),
                 (r for r in d2 if r["type"] == "case"), strict=True)
    checked = 0
    for row, former, repair in paired:
        key = row["document"] + "/" + row["id"]
        results = row["evaluation"]
        prior = original[key]
        if (former["question"] != row["question"] or former["scope"] != row["scope"]
                or repair["evaluation"]["id"] != key or repair["repair"] != row["d2"]
                or repair["evaluation"]["outcome"] != results["outputs"]["d2"]["outcome"]
                or repair["evaluation"]["correct"] != results["correct"]["d2"]
                or prior["correct"] != results["correct"]["scoped_read"]
                or any(prior["run"][k] != v for k, v in results["outputs"]["scoped_read"].items())):
            raise ValueError(f"Decision diverged for {key}")
        for mode, arm in former["retrieval"].items():
            addresses = ["/".join(str(s["address"][k]) for k in ("page", "line", "column"))
                         for s in arm["trace"]["citations"]]
            if addresses != row["forced"]["arms"][mode]["citations"]:
                raise ValueError(f"{mode} packet diverged for {key}")
        checked += 1
    return {"cases": checked, "ordered_packets": 3 * checked, "sources_sha256": filenames}


def write_case_table(path, rows):
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(["document", "id", "question", "expected", "d2_outcome", "d2_correct",
                         "scope_differences", "actual_hybrid", "forced_bm25_rank", "forced_bge_rank",
                         "forced_rrf_rank", "forced_bge_hit", "forced_hybrid_hit", "d2_repair_reason"])
        for row in rows:
            if row["type"] != "case":
                continue
            score = row["evaluation"]
            observed = [c["scores"] for c in score["reference_cells"] if c["scores"]]
            ranks = []
            for arm in ("bm25", "bge"):
                ranks.append(min((h[arm]["rank"] for h in observed if h[arm]["rank"]), default=None))
            ranks.append(min((h["rrf_rank"] for h in observed), default=None))
            writer.writerow([row["document"], row["id"], row["question"], score["reference"]["outcome"],
                             score["outputs"]["d2"]["outcome"], score["correct"]["d2"],
                             ",".join(score["scope_differences"]),
                             "hybrid" in row["routes"]["scoped_read"]["invocations"][0], *ranks,
                             score["packet_hits"]["bge"], score["packet_hits"]["hybrid"], row["d2"]["reason"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--cases-csv", type=Path, help="Write one row per original benchmark question")
    parser.add_argument("--frozen-runs", type=Path, help="Also check parity against three SHA-pinned JSONL files")
    args = parser.parse_args()
    with args.raw.open() as source:
        rows = evaluate((json.loads(line) for line in source), (SCOPE54 / "gold.json").read_bytes(),
                        json.loads(COHORTS.read_bytes()), SCOPE54 / "manifest.json")
    metrics = summary(rows)
    if args.frozen_runs is not None:
        metrics["frozen_parity"] = check_frozen(rows, args.frozen_runs)
    with args.audit.open("w") as target:
        for row in rows:
            print(json.dumps(row, separators=(",", ":"), allow_nan=False), file=target)
    if args.cases_csv is not None:
        write_case_table(args.cases_csv, rows)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
