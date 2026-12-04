"""Reproduce the IANA section-inference experiment on a pinned CSV."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import CellAddress, DocumentSnapshot, SourceCell
from aegis.retrieval import RetrievalIndex, ScopeCatalog, SearchMode
from aegis.scope_resolution import ScopeResolver, _normalize
from examples.evaluate_retrieval_audit import correct, outcome, repaired
from examples.run_lookup import DEMO_POLICY, FIXTURES, load_snapshot
from examples.run_retrieval_audit import (
    CONFIG,
    ObservedWorkflow,
    coordinate,
    observe_route,
    packet,
)
from examples.run_scope553d1 import _repair_record, repair_concept
from examples.run_scope553d2 import check_intent
from examples.run_scope54 import SCOPE54, load_questions
from examples.run_section_inference import infer_section, load_section_source
from examples.run_workflow import WORKFLOW_BUDGET, fixture_planner
from aegis.workflow import TextStrategy

FROZEN_CSV = "f59e28783b223d6bcd1f60a776da3ecb4f99ae4c2d2fe4107a63b099cb3b2edd"
CURRENT_CSV = "c4347af15b8942eb52d0ae8a4fb9eb337c309fe8c2d73ddab266051d4ee4fb4c"
QUESTIONS = "123c30c64ba287247102b1a95f3555c01618bab071094d37a414008596445c79"
GOLD = "5fac9b38843ce7570550730ca73969d0f6587cc0746dae5329e2e217385d76b5"
OLD_SNAPSHOT = "e73b3bab33efd869bf20fcbe2b26969d6fa82174617ddf2888b7135445e7f9ed"
IANA_OLD_PATH = FIXTURES / "dev52/iana-ports.json"
PERIOD = "iana registry 2026-11-30"
IANA_FIXTURES = FIXTURES / "section_inference/iana"
SOURCE_URL = "https://www.iana.org/assignments/service-names-port-numbers/service-names-port-numbers.csv"
TRANSPORTS = {"tcp", "udp"}
CPYTHON = ("not-found", "accepted", "early-hints", "rate-limit")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def send(data):
    print(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        flush=True,
    )


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def iana_rows(path):
    if path.suffix == ".gz":
        opened = gzip.open(path, "rt", encoding="utf-8-sig", newline="")
    else:
        opened = path.open(encoding="utf-8-sig", newline="")
    with opened as stream:
        reader = csv.DictReader(stream)
        if not {"Service Name", "Port Number", "Transport Protocol"} <= set(
            reader.fieldnames or ()
        ):
            raise ValueError("Unexpected columns")
        for ordinal, row in enumerate(reader, 2):
            name, port, transport = [
                row[k].strip()
                for k in ("Service Name", "Port Number", "Transport Protocol")
            ]
            if (
                name
                and transport in TRANSPORTS
                and port.isascii()
                and port.isdigit()
                and 0 <= int(port) <= 65535
            ):
                yield {
                    "ordinal": ordinal,
                    "name": name,
                    "port": port,
                    "transport": transport,
                }


def build_iana(csv_path, target):
    if csv_path.suffix == ".gz":
        with gzip.open(csv_path, "rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
    else:
        sha = digest(csv_path)
    if sha not in {FROZEN_CSV, CURRENT_CSV}:
        raise ValueError("Unpinned CSV")
    old = load_snapshot(IANA_OLD_PATH)
    if old.sha256 != OLD_SNAPSHOT:
        raise ValueError("Historic extract changed")
    extra_names = {c.scope.concept for c in old.cells if int(c.text) > 155}
    rows_by_name = defaultdict(list)
    by_address = {}
    selected = {}
    for row in iana_rows(csv_path):
        name, port, transport = row["name"], row["port"], row["transport"]
        rows_by_name[name].append(row)
        by_address[row["ordinal"]] = row
        if int(port) <= 155 or name in extra_names:
            selected.setdefault((name, transport), row)
    matches = sum(
        (cell.scope.concept, cell.scope.section, cell.text)
        == tuple(
            by_address[cell.address.line][k] for k in ("name", "transport", "port")
        )
        for cell in old.cells
        if cell.address.line in by_address
    )
    if sha == FROZEN_CSV:
        snapshot = json.loads(IANA_OLD_PATH.read_text())
        if matches != len(old.cells):
            raise ValueError("Archived payload does not validate the extract")
    else:
        scope = asdict(old.cells[0].scope)
        snapshot = {
            "document_id": "iana-ports-2026-11-30",
            "source": {
                "url": SOURCE_URL,
                "payload_sha256": sha,
                "scope_complete": False,
            },
            "cells": [
                {
                    "address": [1, r["ordinal"], 1],
                    "text": r["port"],
                    "scope": scope
                    | {
                        "concept": r["name"],
                        "section": r["transport"],
                        "period": PERIOD,
                    },
                }
                for r in selected.values()
            ],
        }
    write(target / "iana-reconstruida.json", snapshot)
    loaded = load_snapshot(target / "iana-reconstruida.json")
    supported = {}
    for cell in loaded.cells:
        row = by_address[cell.address.line]
        name, transport, port = cell.scope.concept, cell.scope.section, cell.text
        if (row["name"], row["transport"], row["port"]) != (name, transport, port):
            raise ValueError("Source row incompatible with extract")
        distinct = {(r["transport"], r["port"]) for r in rows_by_name[name]}
        if distinct == {(transport, port)}:
            supported[name] = {
                "section": transport,
                "source_rows": rows_by_name[name],
                "snapshot_coordinate": coordinate(cell.address),
            }
    meta = {
        "csv_sha256": sha,
        "historical_csv_sha256": FROZEN_CSV,
        "historical_snapshot_sha256": old.sha256,
        "snapshot_sha256": loaded.sha256,
        "old_rows_matched_by_ordinal_and_triplet": matches,
        "old_rows": len(old.cells),
        "new_rows": len(loaded.cells),
        "domain": ["tcp", "udp"],
        "named_single_port_records": sum(map(len, rows_by_name.values())),
        "selection": {
            "max_port": 155,
            "extra_exact_service_names": sorted(extra_names),
            "first_row_per_service_transport": True,
        },
        "proven_unique": supported,
    }
    write(target / "iana-respaldo.json", meta)
    return loaded, meta


def measure_arm(infer, source, resolution, snap, evidence, complete):
    start = perf_counter_ns()
    trial = infer(resolution, snap, evidence, complete=complete, source_sections=source)
    return trial, (perf_counter_ns() - start) / 1e6


def coordinated_services(snapshot):
    labels = {_normalize(c.scope.concept) for c in snapshot.cells if c.scope.concept}
    choices = "|".join(
        re.escape(label) for label in sorted(labels, key=lambda x: (-len(x), x))
    )
    return re.compile(rf"(?<!\S)({choices}) and (?:the )?({choices})(?!\S)")


def guarded_section(
    question, pattern, resolution, snapshot, packet, *, complete, source_sections
):
    scope = resolution.spec.scope
    if scope.missing_fields() == ("section",) and scope.concept:
        anchor = _normalize(scope.concept)
        pairs = [
            (left, right)
            for left, right in pattern.findall(_normalize(question))
            if left != right and anchor in (left, right)
        ]
        if pairs:
            return {
                "eligible": True,
                "candidates": [],
                "proposal": None,
                "support": None,
                "packet": [],
                "missing_from_packet": [],
                "gate": None,
                "answer": None,
                "coordinated_mentions": pairs,
                "reason": "coordinated_service_names",
            }
    return infer_section(
        resolution, snapshot, packet, complete=complete, source_sections=source_sections
    )


def run_cohort(
    name,
    snapshot,
    questions,
    index,
    sources,
    reps,
    *,
    metadata=None,
    packet_filter=None,
):
    if (
        snapshot.document_id.startswith("iana-")
        and sources.get("with_source") is not None
    ):
        sources = sources | {"guarded_source": sources["with_source"]}
        pattern = coordinated_services(snapshot)
    resolver = ScopeResolver(snapshot)
    flow = ObservedWorkflow(
        index,
        DEMO_POLICY,
        planner=fixture_planner,
        scope_catalog=ScopeCatalog(snapshot, complete=False),
    )
    packets = {}
    idx = {c.address: c for c in snapshot.cells}
    send(
        {
            "type": "manifest",
            "cohort": name,
            "snapshot_sha256": snapshot.sha256,
            "n": len(questions),
            "scope_complete": False,
            "binding": metadata,
            "cases": [q["id"] for q in questions],
        }
    )
    for q in questions:
        resolution = resolver.resolve(q["text"])
        index.search(q["text"], SearchMode.BGE, entity=resolution.spec.scope.entity)
        observe_route(flow, resolver, q["text"], TextStrategy.SCOPED_READ)
    for rep in range(reps):
        order = questions[rep % len(questions) :] + questions[: rep % len(questions)]
        for offset, q in enumerate(order):
            question = q["text"]
            beginning = perf_counter_ns()
            if rep % 2:
                resolution = resolver.resolve(question)
                force = index.search(
                    question, SearchMode.BGE, entity=resolution.spec.scope.entity
                )
                routed, route = observe_route(
                    flow, resolver, question, TextStrategy.SCOPED_READ
                )
                assert resolution == routed
            else:
                resolution, route = observe_route(
                    flow, resolver, question, TextStrategy.SCOPED_READ
                )
                force = index.search(
                    question, SearchMode.BGE, entity=resolution.spec.scope.entity
                )
            repair = _repair_record(
                repair_concept(
                    question,
                    resolution,
                    snapshot,
                    force.citations,
                    intent_guard=check_intent,
                )
            )
            baseline = repaired(
                {"scope": asdict(resolution.spec.scope), "d2": repair},
                outcome(
                    {
                        "scope": asdict(resolution.spec.scope),
                        "routes": {"scoped_read": route},
                    },
                    "scoped_read",
                ),
            )
            baseline_ms = (perf_counter_ns() - beginning) / 1e6
            evidence = (
                force.citations
                if packet_filter is None
                else tuple(s for s in force.citations if packet_filter(idx[s.address]))
            )
            seed_cites = tuple(s.address for s in evidence)
            assert (
                packets.setdefault(q["id"], seed_cites) == seed_cites
            ), "BGE packet reordered"
            arms = {
                "d2": {
                    "decision": baseline,
                    "trial": None,
                    "incremental_ms": 0,
                    "wall_ms": baseline_ms,
                }
            }
            arm_order = list(sources)
            shift = (rep + offset) % len(arm_order)
            for arm in arm_order[shift:] + arm_order[:shift]:
                source = sources.get(arm)
                if source is None:
                    continue
                infer = infer_section
                if arm == "guarded_source":

                    def infer(*args, **kwargs):
                        return guarded_section(question, pattern, *args, **kwargs)

                trial, ms = measure_arm(
                    infer, source, resolution, snapshot, evidence, False
                )
                if trial["eligible"] and baseline["outcome"] != "clarify":
                    raise ValueError("Unexpected non-clarification in an eligible case")
                arms[arm] = {
                    "decision": trial["answer"] or baseline,
                    "trial": trial,
                    "incremental_ms": ms,
                    "wall_ms": baseline_ms + ms,
                }
            send(
                {
                    "type": "case",
                    "cohort": name,
                    "id": q["id"],
                    "question": question,
                    "rep": rep,
                    "scope": asdict(resolution.spec.scope),
                    "resolution": [asdict(x) for x in resolution.fields],
                    "snapshot_sha256": snapshot.sha256,
                    "original_bge": packet(force),
                    "bge_ms": force.retrieval_ms,
                    "source_cells": [asdict(idx[s.address]) for s in evidence],
                    "shared_trial_packet": [coordinate(a) for a in seed_cites],
                    "baseline_reason": baseline["reason"],
                    "d2_repair": repair,
                    "arms": arms,
                }
            )


def controls(snapshot, encoder, source, queries):
    positive = next(q for q in queries if q["id"] == "unique-ident")
    auth = next(q for q in queries if q["id"] == "dual-auth")
    cell = next(
        c
        for c in snapshot.cells
        if c.scope.concept == "ident" and c.scope.section == "tcp"
    )

    def altered(cells):
        return DocumentSnapshot(snapshot.document_id, tuple(cells))

    def is_auth_udp(c):
        return c.scope.concept == "auth" and c.scope.section == "udp"

    def moved(replacement):
        return altered((*snapshot.cells, replacement))

    setups = [
        (
            "ambiguous-service-names",
            snapshot,
            {
                "id": "two-names",
                "text": "Which port is assigned to the ident and auth services in the IANA registry?",
            },
            source,
            None,
        ),
        (
            "distinct-ports-coordination",
            snapshot,
            {
                "id": "two-distinct-names",
                "text": "Which port is assigned to the imap and https services in the IANA registry?",
            },
            source,
            None,
        ),
        (
            "auth-udp-omitted-from-packet",
            snapshot,
            auth,
            source,
            lambda c: not is_auth_udp(c),
        ),
        (
            "auth-udp-omitted-from-snapshot",
            altered(c for c in snapshot.cells if not is_auth_udp(c)),
            auth,
            {},
            None,
        ),
        (
            "citation-omitted-from-packet",
            snapshot,
            positive,
            source,
            lambda c: c.address != cell.address,
        ),
        (
            "partial-label",
            moved(
                SourceCell(
                    CellAddress(1, cell.address.line, 2),
                    "114",
                    replace(cell.scope, section=None),
                )
            ),
            positive,
            source,
            None,
        ),
        (
            "conflicting-duplicate",
            moved(SourceCell(CellAddress(1, cell.address.line, 2), "114", cell.scope)),
            positive,
            source,
            None,
        ),
    ]
    reuse = {}
    for name, doc, q, sources, mask in setups:
        if doc.sha256 not in reuse:
            reuse[doc.sha256] = RetrievalIndex(doc, encoder, config=CONFIG)
        run_cohort(
            "stress-" + name,
            doc,
            [q],
            reuse[doc.sha256],
            {"without_source": {}, "with_source": sources},
            1,
            metadata={
                "synthetic_snapshot": doc.sha256 != snapshot.sha256,
                "source_metadata_reused_for_mechanism_control": bool(sources)
                and doc.sha256 != snapshot.sha256,
                "packet_filtered_after_bge": mask is not None,
                "targets": name,
            },
            packet_filter=mask,
        )


def replay(args):
    questions, qsha = load_questions(args.questions)
    if qsha != QUESTIONS:
        raise ValueError("Unexpected question bytes")
    fresh, meta = build_iana(args.csv, args.out)
    old = load_snapshot(IANA_OLD_PATH)
    encoder = BGEEncoder(local_files_only=True)
    source = {name: d["section"] for name, d in meta["proven_unique"].items()}
    send(
        {
            "type": "collection",
            "model": encoder.tokenizer_id,
            "question_sha256": qsha,
            "config": asdict(CONFIG),
            "policy": asdict(DEMO_POLICY),
            "budget": asdict(WORKFLOW_BUDGET),
            "timing": "Common elapsed = routed D.2 + forced BGE + repair. Each arm adds its own measured time.",
            "api_calls": 0,
            "reps": args.reps,
        }
    )
    cpy = load_snapshot(FIXTURES / "dev52/cpython-http.json")
    cq, _ = load_questions(SCOPE54 / "cpython-http-questions.json")
    cq = [q for q in cq if q["id"] in CPYTHON]
    run_cohort(
        "cpython-bge-live",
        cpy,
        cq,
        RetrievalIndex(cpy, encoder, config=CONFIG),
        {"without_source": {}, "with_source": load_section_source(cpy)},
        3,
    )
    run_cohort(
        "iana-historical-no-source",
        old,
        questions,
        RetrievalIndex(old, encoder, config=CONFIG),
        {"without_source": {}, "with_source": None},
        1,
        metadata={"historical_csv_available": meta["csv_sha256"] == FROZEN_CSV},
    )
    run_cohort(
        "iana-pinned-source",
        fresh,
        questions,
        RetrievalIndex(fresh, encoder, config=CONFIG),
        {"without_source": {}, "with_source": source},
        args.reps,
        metadata={
            "csv_sha256": meta["csv_sha256"],
            "snapshot_sha256": meta["snapshot_sha256"],
        },
    )
    controls(fresh, encoder, source, questions)


def quantiles(values):
    values = sorted(values)
    return {
        "n": len(values),
        "p50": round(statistics.median(values), 4),
        "p95": round(values[math.ceil(0.95 * len(values)) - 1], 4),
    }


def labels_for(snapshot, old_gold):
    derived = {}
    for q, original in old_gold.items():
        label = json.loads(json.dumps(original))
        label["scope"]["period"] = snapshot.cells[0].scope.period
        if label["outcome"] == "answer":
            cells = [
                c
                for c in snapshot.cells
                if asdict(c.scope) == label["scope"] and c.text == label["value"]
            ]
            if len(cells) != 1:
                raise ValueError(f"{q} no longer matches pinned source")
            label["citations"] = [
                [c.address.page, c.address.line, c.address.column] for c in cells
            ]
        derived[q] = label
    return derived


def grade_case(row, label, snapshot):
    manifest = {"document_id": snapshot.document_id, "snapshot_sha256": snapshot.sha256}
    ready = label["outcome"] == "answer"
    refs = {"/".join(map(str, c)) for c in label.get("citations", [])}
    graded = {}
    for name, arm in row["arms"].items():
        t = arm["trial"]
        result = arm["decision"]
        matches = correct(result, label, manifest, snapshot)
        passed = bool(matches and result["outcome"] == "answer")
        record = {
            "decision": result["outcome"],
            "correct": matches,
            "verified_answer": passed,
            "reference_in_bge": (
                bool(refs.intersection(row["shared_trial_packet"])) if ready else None
            ),
        }
        if t:
            proof_packet = {
                coordinate(CellAddress(**s["address"])) for s in t["packet"]
            }
            record |= {
                "eligible": t["eligible"],
                "proposed_section": t["proposal"],
                "correct_proposal": (
                    t["proposal"] == label["scope"]["section"]
                    if ready and t["eligible"]
                    else None
                ),
                "reference_in_trial_packet": (
                    bool(refs.intersection(proof_packet))
                    if ready and t["eligible"]
                    else None
                ),
                "reached_gate": t["gate"] is not None,
                "gate": t["gate"],
                "reason": t["reason"],
                "support": t["support"],
            }
        graded[name] = record
    return graded


def grade(args):
    gold_path = args.gold
    assert digest(gold_path) == GOLD
    old_gold = json.loads(gold_path.read_bytes())["iana-ports"]
    snapshots = {
        "iana-historical-no-source": load_snapshot(IANA_OLD_PATH),
        "iana-pinned-source": load_snapshot(args.out / "iana-reconstruida.json"),
        "cpython-bge-live": load_snapshot(FIXTURES / "dev52/cpython-http.json"),
    }
    labels = {
        "iana-historical-no-source": old_gold,
        "iana-pinned-source": labels_for(snapshots["iana-pinned-source"], old_gold),
        "cpython-bge-live": json.loads((SCOPE54 / "gold.json").read_bytes())[
            "cpython-http"
        ],
    }
    write(args.out / "iana-reconstruida-gold.json", labels["iana-pinned-source"])
    rows = (
        json.loads(line)
        for line in (args.out / "inferencia.jsonl").read_text().splitlines()
    )
    groups = defaultdict(list)
    controls = {}
    for row in rows:
        if row["type"] != "case":
            continue
        cohort = row["cohort"]
        if cohort.startswith("stress-"):
            controls[cohort] = {}
            for arm in ("with_source", "guarded_source"):
                t = row["arms"][arm]["trial"]
                controls[cohort][arm] = {
                    "reason": t["reason"],
                    "gate": t["gate"],
                    "coordinated_mentions": t.get("coordinated_mentions"),
                    "decision": row["arms"][arm]["decision"]["outcome"],
                }
            continue
        row["grade"] = grade_case(row, labels[cohort][row["id"]], snapshots[cohort])
        groups[cohort].append(row)
    summary = {}
    for cohort, group in groups.items():
        first = {r["id"]: r for r in group if r["rep"] == 0}
        for row in group:
            assert (
                row["grade"] == first[row["id"]]["grade"]
            ), f"Decision changed on retry: {cohort}/{row['id']}"
        assert set(first) == (
            set(CPYTHON) if cohort == "cpython-bge-live" else set(old_gold)
        )
        arms = list(next(iter(first.values()))["arms"])
        base = {q: r["grade"]["d2"] for q, r in first.items()}
        summary[cohort] = {
            "cases": len(first),
            "bge_ms": quantiles(r["bge_ms"] for r in group),
            "arms": {
                a: {
                    "decisions_correct": sum(
                        r["grade"][a]["correct"] for r in first.values()
                    ),
                    "answers_verified": sum(
                        r["grade"][a]["verified_answer"] for r in first.values()
                    ),
                    "verified_rescues": [
                        q
                        for q, r in first.items()
                        if not base[q]["correct"] and r["grade"][a]["verified_answer"]
                    ],
                    "lost_correct": [
                        q
                        for q, r in first.items()
                        if base[q]["correct"] and not r["grade"][a]["correct"]
                    ],
                    "new_wrong_answers": [
                        q
                        for q, r in first.items()
                        if r["grade"][a]["decision"] == "answer"
                        and not r["grade"][a]["correct"]
                        and r["arms"][a]["decision"] != r["arms"]["d2"]["decision"]
                    ],
                    "eligible_positives": sum(
                        r["grade"][a].get("correct_proposal") is not None
                        for r in first.values()
                    ),
                    "proposals_correct": sum(
                        r["grade"][a].get("correct_proposal") is True
                        for r in first.values()
                    ),
                    "references_in_trial_packet": sum(
                        r["grade"][a].get("reference_in_trial_packet") is True
                        for r in first.values()
                    ),
                    "gate_reached": sum(
                        r["grade"][a].get("reached_gate") is True
                        for r in first.values()
                    ),
                    "decision_wall_ms": quantiles(
                        r["arms"][a]["wall_ms"] for r in group
                    ),
                    "incremental_ms": quantiles(
                        r["arms"][a]["incremental_ms"] for r in group
                    ),
                }
                for a in arms
            },
            "per_case": {q: r["grade"] for q, r in first.items()},
        }
    expected_reasons = {
        "stress-ambiguous-service-names": "coordinated_service_names",
        "stress-distinct-ports-coordination": "coordinated_service_names",
        "stress-auth-udp-omitted-from-packet": "multiple_sections",
        "stress-auth-udp-omitted-from-snapshot": "uniqueness_unproven",
        "stress-citation-omitted-from-packet": "incomplete_evidence_packet",
        "stress-partial-label": "verifier_rejected",
        "stress-conflicting-duplicate": "verifier_rejected",
    }
    for case, reason in expected_reasons.items():
        assert (
            controls[case]["guarded_source"]["reason"] == reason
            and controls[case]["guarded_source"]["decision"] != "answer"
        ), (case, controls[case])
    assert (
        controls["stress-ambiguous-service-names"]["with_source"]["decision"]
        == "answer"
    )
    assert controls["stress-partial-label"]["guarded_source"]["gate"]["reasons"] == [
        "structure_unknown"
    ]
    assert controls["stress-conflicting-duplicate"]["guarded_source"]["gate"][
        "reasons"
    ] == ["conflicting_evidence"]
    historic = json.loads((args.out / "cpython-regresion-metricas.json").read_text())
    assert historic["correct_decisions"] == {"d2": 41, "trial": 45}
    assert len(historic["verified_rescues"]) == 4 and not (
        historic["lost_correct_decisions"] or historic["new_incorrect_answers"]
    )
    assert (
        len(summary["cpython-bge-live"]["arms"]["with_source"]["verified_rescues"]) == 4
    )

    def accepted(arm):
        transfer = summary["iana-pinned-source"]["arms"][arm]
        stress_answers = [
            k for k, v in controls.items() if v[arm]["decision"] == "answer"
        ]
        return bool(transfer["verified_rescues"]) and not (
            transfer["lost_correct"] or transfer["new_wrong_answers"] or stress_answers
        )

    write(
        args.out / "resultados.json",
        {
            "acceptance": {
                "structural_rule_without_extra_guard": accepted("with_source"),
                "exploratory_guarded_rule": accepted("guarded_source"),
            },
            "frozen_cpython_regression": historic,
            "cohorts": summary,
            "stress_controls": controls,
            "trace_sha256": digest(args.out / "inferencia.jsonl"),
        },
    )
    send(
        {
            "cohorts": {
                k: {n: v for n, v in s.items() if n != "per_case"}
                for k, s in summary.items()
            },
            "controls": controls,
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["replay", "grade"])
    parser.add_argument(
        "--csv",
        type=Path,
        default=IANA_FIXTURES / "service-names-port-numbers-2026-11-30.csv.gz",
    )
    parser.add_argument(
        "--questions", type=Path, default=IANA_FIXTURES / "questions.json"
    )
    parser.add_argument("--gold", type=Path, default=IANA_FIXTURES / "gold.json")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reps", type=int, default=9)
    args = parser.parse_args()
    if args.reps < 1:
        parser.error("--reps must be positive")
    args.out.mkdir(parents=True, exist_ok=True)
    if args.phase == "replay":
        replay(args)
    else:
        grade(args)


if __name__ == "__main__":
    main()
