"""Measure retrieval, packing and the existing numeric gate for ablation 3."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import re
from time import perf_counter_ns
from unittest.mock import patch

from aegis.bge import BGEEncoder
from aegis.evidence import (
    CellAddress,
    DocumentSnapshot,
    LookupScope,
    QuerySpec,
    SourceCell,
    verify_lookup,
)
from aegis.retrieval import (
    DenseIndex,
    Fragment,
    RetrievalIndex,
    ScopeCatalog,
    SearchConfig,
    SearchTrace,
    reciprocal_rank_fusion,
)
from aegis.scope_resolution import ScopeResolver
from examples.evaluate_retrieval_audit import correct, outcome, repaired
from examples.run_long_headings import FIXTURE, HEADING, _pairs, extract_headings
from examples.run_lookup import DEMO_POLICY, load_snapshot
from examples.run_retrieval_audit import ObservedWorkflow, observe_route
from examples.run_workflow import fixture_planner
from aegis.workflow import TextStrategy
from examples.run_scope54 import SCOPE54, load_corpus
from examples.run_scope553d1 import _repair_record, _terms, repair_concept
from examples.run_scope553d2 import check_intent
from examples.run_scope_hierarchy import SectionIndex

CELL_ARMS = ("rrf40", "bge8", "rrf8", "reserve2")
RFC_ARMS = ("flat", "strict", "priority2", "enriched")
CONTROLS = {"clarify", "abstain"}

# Each item anchors a separate fact or part of the rule needed in the answer.
ANCHORS = {
    "escaped-byte": ("percent character", "two hexadecimal digits"),
    "strip-dot": ("remove_dot_segments", "complete path segments"),
    "merge": ("empty path", "last segment"),
    "recompose": (
        "defined(scheme)",
        "defined(authority)",
        "append path",
        "defined(query)",
        "defined(fragment)",
    ),
    "lowercase": ("scheme and host", "lowercase"),
    "source-base": ("not encapsulated", "URI was used to retrieve"),
    "same-document": ("aside from its fragment", "identical to the base URI"),
    "query": ("first question mark", "number sign", "end of the URI", "query       ="),
    "limits": ("MUST be no more than 998", "SHOULD be no more than 78"),
    "wrap": ("folding white space", "CRLF may be inserted"),
    "quote": ("qcontent = qtext / quoted-pair",),
    "date-field": ('"Date" followed', "complete and ready"),
    "blind-copy": ('"Bcc"', "not to be revealed"),
    "thread": ('"References:" and "In-Reply-To:"', "unique message identifiers"),
    "reroute": (
        "Resent fields SHOULD be added",
        "reintroduced",
        "resent-from",
        "resent-date",
    ),
    "optional": ("optional-field", "unstructured"),
    "uid": ("persistent, globally unique identifier",),
    "skip-instance": ("EXDATE", "exceptions for recurring"),
    "extra-instance": ("RDATE", "values for recurring events"),
    "alarm": ("TRIGGER", "when an alarm will trigger", "DURATION", "DATE-TIME"),
    "timezone": ("VTIMEZONE", "STANDARD", "DAYLIGHT"),
    "presence": ("TRANSP", "transparent to busy time"),
    "coordinates": ("GEO", "two SEMICOLON-separated FLOAT", "latitude", "longitude"),
    "completion": ("PERCENT-COMPLETE", "percent completion"),
}


def ms(start):
    return (perf_counter_ns() - start) / 1e6


def coord(address):
    return f"{address.page}/{address.line}/{address.column}"


def p95(values):
    ordered = sorted(values)
    return round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3)


def rotated(items, offset):
    offset %= len(items)
    return items[offset:] + items[:offset]


def run_cells(records, encoder):
    corpus, digest = load_corpus(SCOPE54 / "manifest.json")
    assert records[0]["corpus_sha256"] == digest
    docs = {doc["id"]: doc for doc in corpus["documents"]}
    manifests = {
        row["document_id"]: row for row in records if row["type"] == "manifest"
    }
    for doc_id, doc in docs.items():
        snapshot = load_snapshot(SCOPE54 / doc["document"])
        assert snapshot.sha256 == manifests[doc_id]["snapshot_sha256"]
        resolver = ScopeResolver(snapshot)
        index = RetrievalIndex(snapshot, encoder, config=SearchConfig())
        workflow = ObservedWorkflow(
            index,
            DEMO_POLICY,
            planner=fixture_planner,
            scope_catalog=ScopeCatalog(snapshot, complete=doc["scope_complete"]),
        )
        cases = [
            row
            for row in records
            if row.get("document") == doc_id and row["type"] == "case"
        ]
        for offset, row in enumerate(cases):
            resolution = resolver.resolve(row["question"])
            reference = row["evaluation"]["reference"]
            wanted = {
                "/".join(map(str, addr)) for addr in reference.get("citations", [])
            }
            entity = resolution.spec.scope.entity
            eligible = {
                addr
                for addr, fragment in index._fragments.items()
                if entity is None or fragment.entity in (None, entity)
            }
            arms = {}
            for arm in rotated(CELL_ARMS, offset):
                start = perf_counter_ns()
                cutoff = 8 if arm in ("bge8", "rrf8") else 40
                if arm == "bge8":
                    dense = index._dense.search(row["question"], eligible, cutoff)
                    ranking = [hit.address for hit in dense]
                else:
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        pending = pool.submit(
                            index._bm25.search, row["question"], eligible, cutoff
                        )
                        dense = index._dense.search(row["question"], eligible, cutoff)
                        lexical = pending.result()
                    ranking = [
                        hit.address
                        for hit in reciprocal_rank_fusion(lexical, dense, 60)
                    ]
                    if arm == "reserve2":
                        lexical_addresses = {hit.address for hit in lexical}
                        reserved = [
                            hit.address
                            for hit in dense
                            if hit.address not in lexical_addresses
                        ][:2]
                        ranking = [addr for addr in ranking if addr not in reserved][
                            : 8 - len(reserved)
                        ] + reserved
                spans, _, tokens = index._pack(tuple(ranking[:8]))
                trace = SearchTrace(
                    seeds=tuple(ranking[:8]), citations=spans, packet_tokens=tokens
                )
                with patch.object(index, "search", return_value=trace):
                    actual_resolution, route = observe_route(
                        workflow, resolver, row["question"], TextStrategy.SCOPED_READ
                    )
                assert actual_resolution == resolution
                repair = _repair_record(
                    repair_concept(
                        row["question"],
                        resolution,
                        snapshot,
                        spans,
                        intent_guard=check_intent,
                    )
                )
                evaluated_route = {
                    "scope": row["scope"],
                    "routes": {"scoped_read": route},
                }
                prediction = repaired(
                    {"scope": row["scope"], "d2": repair},
                    outcome(evaluated_route, "scoped_read"),
                )
                elapsed = ms(start)
                actual = [coord(span.address) for span in spans]
                old = {
                    "rrf40": row["forced"]["arms"]["hybrid"],
                    "bge8": row["forced"]["arms"]["bge"],
                    "rrf8": row["forced"]["one_change_packets"]["candidate_k8"],
                }
                arms[arm] = {
                    "ms": elapsed,
                    "tokens": tokens,
                    "citations": actual,
                    "first_reference": next(
                        (
                            i
                            for i, addr in enumerate(ranking, 1)
                            if coord(addr) in wanted
                        ),
                        None,
                    ),
                    "hit": bool(wanted.intersection(actual)),
                    "all_annotated": bool(wanted) and wanted <= set(actual),
                    "correct": correct(
                        prediction,
                        reference,
                        {"document_id": doc_id, "snapshot_sha256": snapshot.sha256},
                        snapshot,
                    ),
                    "outcome": prediction["outcome"],
                    "archived_packet_match": (
                        actual == old[arm]["citations"] if arm in old else None
                    ),
                }
            yield {
                "kind": "cell",
                "id": f'{doc_id}/{row["id"]}',
                "expected": reference["outcome"],
                "references": sorted(wanted),
                "d2_correct": row["evaluation"]["correct"]["d2"],
                "arms": arms,
            }


def normalized(text):
    return " ".join(text.lower().split())


def run_rfc(source, encoder):
    questions = json.loads((FIXTURE / "questions.json").read_bytes())
    gold = json.loads((FIXTURE / "gold.json").read_bytes())
    for doc in questions["documents"]:
        name = doc["id"]
        raw = (source / f"{name}.txt").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == doc["sha256"]
        text = raw.decode()
        headings = extract_headings(text)
        hierarchy = SectionIndex(_pairs(headings, name, doc["title"]))
        flat = hierarchy.build_dense(encoder)
        by_addr = {
            addr: concept.split(" ", 1)[0]
            for addr, (_, concept) in hierarchy.pairs.items()
        }
        lines = text.splitlines()
        starts = [
            (i, m[1]) for i, line in enumerate(lines) if (m := HEADING.fullmatch(line))
        ]
        blocks = {}
        for (start, section), (end, _) in zip(
            starts, starts[1:] + [(len(lines), None)]
        ):
            blocks[section] = " ".join(
                line.strip()
                for line in lines[start + 1 : end]
                if not re.search(r"^\s*RFC \d+|\[Page \d+\]", line)
            )
        assert all(
            all(
                normalized(anchor) in normalized(blocks[ref])
                for anchor in ANCHORS[case]
            )
            for case, ref in gold[name].items()
            if ref not in CONTROLS
        )
        excerpts = {
            addr: " ".join(blocks[section].split()[:96])
            for addr, section in by_addr.items()
        }
        texts = {}
        for addr, (section, concept) in hierarchy.pairs.items():
            first = re.split(
                r"(?<=[.!?])\s+", blocks[by_addr[addr]].strip(), maxsplit=1
            )[0]
            title = f"Section: {section}. Concept: {concept}."
            candidate = f"{title} {first}".strip()
            texts[addr] = (
                candidate
                if encoder.count_tokens(candidate) <= encoder.max_tokens
                else title
            )
        enriched = DenseIndex(
            [Fragment(addr, None, body) for addr, body in texts.items()], encoder
        )
        addresses = set(by_addr)
        rfc_scope = LookupScope(name, None, "rfc", None, None, None)
        frozen = DocumentSnapshot(
            name,
            tuple(
                SourceCell(addr, excerpts[addr], rfc_scope)
                for addr in sorted(addresses)
            ),
        )
        addr_by_section = {section: addr for addr, section in by_addr.items()}
        for offset, (case, question) in enumerate(doc["questions"].items()):
            ref = gold[name][case]
            arms = {}
            for arm in rotated(RFC_ARMS, offset):
                start = perf_counter_ns()
                allowed = addresses
                if arm in ("strict", "priority2"):
                    _, shortlist = hierarchy.shortlist(
                        " ".join(sorted(_terms(question)))
                    )
                    allowed = {
                        addr
                        for addr, (parent, _) in hierarchy.pairs.items()
                        if parent in shortlist
                    }
                idx = enriched if arm == "enriched" else flat
                candidates = allowed if arm == "strict" else addresses
                ranking = list(idx.search(question, candidates, len(candidates)))
                if arm == "priority2":
                    picks = [hit for hit in ranking if hit.address in allowed][:2]
                    ranking = picks + [hit for hit in ranking if hit not in picks]
                packet = {}
                count = 0
                for hit in ranking[:8]:
                    addr = hit.address
                    section = by_addr[addr]
                    excerpt = f"{section}. {headings[section]}\n{excerpts[addr]}"
                    tokens = encoder.count_tokens(
                        "\n\n".join([*packet.values(), excerpt])
                    )
                    if tokens <= 768:
                        packet[section] = excerpt
                        count = tokens
                # RFC prose has neither a numeric unit nor a numeric value kind.
                scope = LookupScope(
                    name, None, "rfc", next(iter(packet), None), None, None
                )
                spans = tuple(
                    frozen.cite(addr_by_section[section]) for section in packet
                )
                gate = verify_lookup(QuerySpec(scope), frozen, spans)
                elapsed = ms(start)
                required = ANCHORS.get(case, ()) if ref not in CONTROLS else ()
                matches = [
                    anchor
                    for anchor in required
                    if normalized(anchor) in normalized(packet.get(ref, ""))
                ]
                arms[arm] = {
                    "ms": elapsed,
                    "rank": next(
                        (
                            i
                            for i, hit in enumerate(ranking, 1)
                            if by_addr[hit.address] == ref
                        ),
                        None,
                    ),
                    "tokens": count,
                    "sections": list(packet),
                    "top": by_addr[ranking[0].address] if ranking else None,
                    "scored": len(candidates),
                    "gate": asdict(gate),
                    "anchors_found": matches,
                    "all_anchors": bool(required) and len(matches) == len(required),
                }
            yield {
                "kind": "rfc",
                "id": f"{name}/{case}",
                "expected": ref,
                "anchors": list(ANCHORS.get(case, ())),
                "arms": arms,
            }


def summarize(rows, arms, baseline, family):
    positive = (
        [row for row in rows if row["expected"] not in CONTROLS]
        if family == "rfc"
        else [row for row in rows if row["expected"] == "answer"]
    )
    rank_key = "first_reference" if family == "cell" else "rank"
    cite = (
        (lambda arm, row: row["arms"][arm]["hit"])
        if family == "cell"
        else (lambda arm, row: row["expected"] in row["arms"][arm]["sections"])
    )
    return {
        arm: {
            "top": {
                k: sum(
                    (row["arms"][arm][rank_key] or math.inf) <= k for row in positive
                )
                for k in (1, 3, 8)
            },
            "lost_top3": [
                row["id"]
                for row in positive
                if (row["arms"][baseline][rank_key] or math.inf) <= 3
                and (row["arms"][arm][rank_key] or math.inf) > 3
            ],
            "citations": sum(cite(arm, row) for row in positive),
            "gained_citations": [
                row["id"]
                for row in positive
                if cite(arm, row) and not cite(baseline, row)
            ],
            "lost_citations": [
                row["id"]
                for row in positive
                if cite(baseline, row) and not cite(arm, row)
            ],
            "complete_annotated_support": sum(
                row["arms"][arm]["all_anchors" if family == "rfc" else "all_annotated"]
                for row in positive
            ),
            "p95_ms": p95(row["arms"][arm]["ms"] for row in rows),
            "tokens_total": sum(row["arms"][arm]["tokens"] for row in rows),
            **(
                {
                    "correct": sum(row["arms"][arm]["correct"] for row in rows),
                    "lost_correct": [
                        row["id"]
                        for row in rows
                        if row["d2_correct"] and not row["arms"][arm]["correct"]
                    ],
                    "verified_rescues": [
                        row["id"]
                        for row in positive
                        if not row["d2_correct"] and row["arms"][arm]["correct"]
                    ],
                    "wrong_answers": [
                        row["id"]
                        for row in rows
                        if row["arms"][arm]["outcome"] == "answer"
                        and not row["arms"][arm]["correct"]
                    ],
                    "archived_packets_equal": sum(
                        row["arms"][arm]["archived_packet_match"] is True
                        for row in rows
                    ),
                    "hits_among_44": sum(
                        cite(arm, row) and not row["d2_correct"] for row in positive
                    ),
                }
                if family == "cell"
                else {}
            ),
        }
        for arm in arms
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--rfc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", choices=("cells", "rfc"))
    args = parser.parse_args()
    encoder = BGEEncoder(local_files_only=True)
    encoder.encode_query("document retrieval")
    args.out.mkdir(exist_ok=True, parents=True)
    cell_path = args.out / "cells.jsonl"
    rfc_path = args.out / "rfc.jsonl"
    if args.only != "rfc":
        cells = list(
            run_cells(
                [json.loads(line) for line in args.audit.read_bytes().splitlines()],
                encoder,
            )
        )
        cell_path.write_text("".join(json.dumps(row) + "\n" for row in cells))
    if args.only != "cells":
        rfc = list(run_rfc(args.rfc, encoder))
        rfc_path.write_text("".join(json.dumps(row) + "\n" for row in rfc))
    if not cell_path.exists() or not rfc_path.exists():
        return
    cells = [json.loads(line) for line in cell_path.read_bytes().splitlines()]
    rfc = [json.loads(line) for line in rfc_path.read_bytes().splitlines()]
    summary = {
        "encoder": encoder.tokenizer_id,
        "audit_sha256": hashlib.sha256(args.audit.read_bytes()).hexdigest(),
        "cells": summarize(cells, CELL_ARMS, "bge8", "cell"),
        "rfc": summarize(rfc, RFC_ARMS, "flat", "rfc"),
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
