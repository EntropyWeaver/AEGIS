"""Ablate catalog order, overflow compaction and same-snapshot READ recovery."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from importlib.metadata import version
from pathlib import Path
from threading import RLock
from time import perf_counter_ns

from aegis.bge import BGEEncoder, BGE_MODEL, BGE_REVISION
from aegis.evidence import (
    CellAddress, DocumentSnapshot, GateResult, GateStatus, LookupScope, QuerySpec,
    SourceCell, ValueKind, verify_lookup,
)
from aegis.retrieval import RetrievalIndex, ScopeCatalog, ScopePacket, ScopePacketStatus, SearchConfig
from aegis.routing import Route
from aegis.scope_resolution import ScopeResolver
from aegis.workflow import Request, SystemMode, TextStrategy, Workflow
from examples.evaluate_routing_pairs import _score
from examples.evaluate_scope54 import _grounded
from examples.run_lookup import DEMO_POLICY, load_snapshot, parse_scope
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope552 import AnnotatedScopeResolver
from examples.run_workflow import WORKFLOW_BUDGET, fixture_planner

ARMS = ("hybrid_scope", "catalog", "catalog_compact", "catalog_read")
CONFIG = SearchConfig()
WEIGHTS = "c7c1988aae201f80cf91a5dbbd5866409503b89dcaba877ca6dba7dd0a5167d7"
COLD_CASE = "nasa-metric/mass-mars"
SERIALIZE_ENCODER = ContextVar("serialize_encoder", default=False)
SEARCH_ERRORS = ContextVar("search_errors", default=None)
COMPACT_OVERFLOW = ContextVar("compact_overflow", default=False)


class BenchmarkEncoder(BGEEncoder):
    """Optionally serialize calls that share the model and mutable tokenizer."""

    def __init__(self, *, model_path):
        super().__init__(local_files_only=True, model_path=model_path)
        self.lock = RLock()

    def count_tokens(self, text):
        # encode_query also counts its input. Use the same reentrant lock.
        if SERIALIZE_ENCODER.get():
            with self.lock:
                return super().count_tokens(text)
        return super().count_tokens(text)

    def encode_query(self, text):
        if SERIALIZE_ENCODER.get():
            with self.lock:
                return super().encode_query(text)
        return super().encode_query(text)


class DiagnosticIndex(RetrievalIndex):
    def search(self, *args, **kwargs):
        try:
            return super().search(*args, **kwargs)
        except Exception as error:
            if (errors := SEARCH_ERRORS.get()) is not None:
                errors.append(f"{type(error).__name__}: {error}")
            raise



@dataclass(frozen=True)
class AuditedPacket(ScopePacket):
    full_gate: GateResult | None = None


class CompactOverflowIndex(DiagnosticIndex):
    """Only change packets that would overflow the original limits."""

    def pack_scope(self, catalog: ScopeCatalog, scope: LookupScope, *, max_cells: int) -> ScopePacket:
        packet = super().pack_scope(catalog, scope, max_cells=max_cells)
        if not COMPACT_OVERFLOW.get() or packet.status is not ScopePacketStatus.PACKET_LIMIT:
            return packet
        candidates = catalog.candidates(scope)
        spans = tuple(self.snapshot.cite(address) for address in candidates)
        gate = verify_lookup(QuerySpec(scope), self.snapshot, spans)
        if gate.plan is None:
            return AuditedPacket(packet.status, len(spans), full_gate=gate)
        # Exact numerical equivalence, provenance, scope and structural certainty
        # have been checked across the entire catalog result. Pack one authentic cite.
        for span in gate.plan.citations:
            citations, _, tokens = self._pack((span.address,))
            if citations:
                return AuditedPacket(ScopePacketStatus.PACKED, len(spans), citations, tokens, gate)
        return AuditedPacket(packet.status, len(spans), full_gate=gate)


def ms(start):
    return (perf_counter_ns() - start) / 1e6


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def coords(spans):
    return [list(asdict(span.address).values()) for span in spans]


def catalog_read(flow, question, resolver):
    """Try READ only for an empty incomplete catalog and keep the original deadline."""
    started = perf_counter_ns()
    text_run = flow.run_text(question, WORKFLOW_BUDGET, resolver, strategy=TextStrategy.SCOPE_ONLY)
    run = text_run.run
    packet = run.scope_packet
    initial = run.initial_verification
    if packet and packet.status is ScopePacketStatus.EMPTY and initial.decision.route is Route.READ:
        request = Request(question, text_run.resolution.spec, SystemMode.AEGIS, WORKFLOW_BUDGET)
        run = flow._invoke({
            "request": request, "scope_packet": packet, "initial_verification": initial,
            "initial_elapsed_ns": run.initial_elapsed_ns, "evidence": run.evidence,
            "events": run.events[:-1],
        }, started)
        return replace(text_run, run=run)
    return text_run


@dataclass(frozen=True)
class Case:
    doc: str
    id: str
    question: str
    resolver: ScopeResolver
    label: dict
    group: str


@dataclass(frozen=True)
class Dataset:
    snapshot: DocumentSnapshot
    complete: bool
    cases: tuple[Case, ...]
    manifest: dict

    def workflow(self, encoder):
        return Workflow(CompactOverflowIndex(self.snapshot, encoder, config=CONFIG), DEMO_POLICY,
                        planner=fixture_planner, scope_catalog=ScopeCatalog(self.snapshot, complete=self.complete))


def historical(corpus_path, gold, *, cold=False):
    corpus, _ = load_corpus(corpus_path)
    for doc in corpus["documents"]:
        if cold and doc["id"] != COLD_CASE.split("/")[0]:
            continue
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, digest = load_questions(corpus_path.parent / doc["questions"])
        resolver = ScopeResolver(snapshot)
        cases = []
        for question in questions:
            case_id, query = question["id"], question["text"]
            if cold and f"{snapshot.document_id}/{case_id}" != COLD_CASE:
                continue
            label = gold[snapshot.document_id][case_id]
            cases.append(Case(snapshot.document_id, case_id, query, resolver, label, "text"))
            spec = QuerySpec(parse_scope(label["scope"]))
            if not cold and not spec.scope.missing_fields():
                oracle = AnnotatedScopeResolver(snapshot.sha256, query, spec)
                cases.append(Case(snapshot.document_id, case_id, query, oracle, label, "oracle"))
        manifest = {"doc": snapshot.document_id, "snapshot_sha256": snapshot.sha256,
                    "questions_sha256": digest, "scope_complete": doc["scope_complete"]}
        yield Dataset(snapshot, doc["scope_complete"], tuple(cases), manifest)


def stress():
    scope = LookupScope("calibration lab", "settling duration", "rev b", "line a", "seconds", ValueKind.VALUE)
    alternative = replace(scope, section="line b")
    partial = replace(scope, section=None)

    def cell(line, value, labels=scope):
        return SourceCell(CellAddress(1, line, 1), value, labels)

    distractors = tuple(cell(i, "19", alternative) for i in range(50, 56))
    visible = cell(1, "29")
    contradiction = cell(3, "41")
    distant = cell(90, "88")
    incomplete = cell(91, "88", partial)
    crowd = tuple(cell(i, "29") for i in range(1, 13))
    token_limit = tuple(cell(i, "29") for i in range(1, 36))
    cell_limit = tuple(cell(i, "29") for i in range(1, 66))
    fixtures = {
        "catalogue-full-miss": (distractors, True, None),
        "catalogue-incomplete-miss": (distractors, False, None),
        "unambiguous-in-incomplete": ((visible, *distractors), False, "29"),
        "numeric-equivalents": ((visible, cell(2, "29.0"), *distractors), False, "29"),
        "visible-conflict-in-incomplete": ((visible, contradiction, *distractors), False, None),
        "conflict-below-top8": ((*crowd, distant, *distractors), False, None),
        "partial-label-below-top8": ((*crowd, incomplete, *distractors), False, None),
        "token-limit": ((*token_limit, *distractors), False, "29"),
        "cell-limit": (cell_limit, False, "29"),
        "conflict-omitted-from-snapshot": ((visible, *distractors), False, None),
        "conflict-over-token-limit": ((*token_limit, distant), False, None),
        "partial-over-cell-limit": ((*cell_limit, incomplete), False, None),
        "equivalents-over-cell-limit": ((*cell_limit, cell(90, "29.00")), False, "29"),
    }
    question = "What is the settling duration for line A in seconds, calibration lab revision B?"
    for case_id, (cells, complete, expected) in fixtures.items():
        snapshot = DocumentSnapshot("lab-stress", tuple(cells))
        resolver = AnnotatedScopeResolver(snapshot.sha256, question, QuerySpec(scope))
        label = {"scope": asdict(scope), "outcome": "answer" if expected else "abstain",
                 "value": expected, "basis": "full_source" if case_id == "conflict-omitted-from-snapshot" else "snapshot"}
        case = Case(snapshot.document_id, case_id, question, resolver, label, "stress")
        manifest = {"id": case_id, "doc": snapshot.document_id, "snapshot_sha256": snapshot.sha256,
                    "scope_complete": complete, "cells": [asdict(item) for item in cells]}
        if label["basis"] == "full_source":
            manifest["excluded"] = asdict(contradiction)
        yield Dataset(snapshot, complete, (case,), manifest)


def capture(flow, arm, case, complete):
    errors = []
    error_token = SEARCH_ERRORS.set(errors)
    compact_token = COMPACT_OVERFLOW.set(arm == "catalog_compact")
    start = perf_counter_ns()
    try:
        if arm == "catalog_read":
            result = catalog_read(flow, case.question, case.resolver)
        else:
            strategy = TextStrategy.SCOPED_READ if arm == "hybrid_scope" else TextStrategy.SCOPE_ONLY
            result = flow.run_text(case.question, WORKFLOW_BUDGET, case.resolver, strategy=strategy)
        wall_ms = ms(start)
    finally:
        COMPACT_OVERFLOW.reset(compact_token)
        SEARCH_ERRORS.reset(error_token)
    run, resolution = result.run, result.resolution
    packet, plan = run.scope_packet, run.answer.plan
    gate = (run.final_verification or run.initial_verification).gate
    full_gate = packet.full_gate if isinstance(packet, AuditedPacket) else None
    fact = {"value": str(plan.value), "unit": plan.scope.unit,
            "citations": [asdict(span) for span in plan.citations]} if plan else None
    scope = asdict(resolution.spec.scope)
    record = {"outcome": run.answer.outcome, "reason": run.answer.reason, "fact": fact, "scope": scope}
    grounded = _grounded(record, flow.index.snapshot) if plan else None
    if case.group == "stress":
        correct = (record["outcome"] == case.label["outcome"]
                   and (not plan or (grounded and str(plan.value) == case.label["value"])))
    else:
        correct = (_score(record, case.label, {"document_id": case.doc, "snapshot_sha256": flow.index.snapshot.sha256})
                   and (record["outcome"] == "clarify" or scope == case.label["scope"])
                   and (not plan or grounded))
    return {
        "id": case.id, "doc": case.doc, "group": case.group, "complete_catalog": complete,
        "arm": arm, "ms": round(wall_ms, 4), "correct": bool(correct),
        "scope_exact": scope == case.label["scope"], "missing": list(resolution.spec.scope.missing_fields()),
        "scope": scope, "outcome": record["outcome"], "reason": record["reason"], "gate": gate.status,
        "gate_reasons": gate.reasons, "full_gate": full_gate.status if full_gate else None,
        "full_gate_reasons": full_gate.reasons if full_gate else None,
        "checked_on_overflow": len(full_gate.plan.citations) if full_gate and full_gate.plan else (
            packet.candidates if full_gate else None),
        "expected": case.label["outcome"], "basis": case.label.get("basis", "gold"),
        "value": fact["value"] if fact else None, "unit": fact["unit"] if fact else None,
        "grounded": grounded, "citations": coords(plan.citations) if plan else [],
        "hybrid_citations": coords(run.hybrid.citations) if run.hybrid else None,
        "packet": packet.status if packet else None, "candidates": packet.candidates if packet else None,
        "tokens": packet.packet_tokens if packet else None,
        "search_error": errors[0] if errors else None,
        "read_calls": run.agent.model_calls if run.agent else 0,
        "tool_calls": run.agent.tool_calls if run.agent else 0,
        "events": [asdict(event) for event in run.events],
    }


def quantiles(values):
    values = sorted(values)
    if not values:
        return {"n": 0}
    return {"n": len(values), "p50": round(statistics.median(values), 3),
            "p95": round(values[math.ceil(0.95 * len(values)) - 1], 3)}


def summarize(rows):
    return {
        "correct": sum(row["correct"] for row in rows), "n": len(rows),
        "scope_exact": sum(row["scope_exact"] for row in rows),
        "resolved": sum(not row["missing"] for row in rows),
        "outcomes": dict(Counter(row["outcome"] for row in rows)),
        "correct_answers": sum(row["outcome"] == "answer" and row["correct"] for row in rows),
        "wrong_answers": [row["id"] for row in rows if row["outcome"] == "answer" and not row["correct"]],
        "abstention_reasons": dict(Counter(row["reason"] for row in rows if row["outcome"] == "abstain")),
        "abstention_gate_reasons": dict(Counter(
            reason for row in rows if row["outcome"] == "abstain"
            for reason in (row["full_gate_reasons"] or row["gate_reasons"]))),
        "clarification_reasons": dict(Counter(row["reason"] for row in rows if row["outcome"] == "clarify")),
        "fallbacks": sum(any(event["stage"] == "read" for event in row["events"]) for row in rows),
        "read_calls": sum(row["read_calls"] for row in rows),
        "hybrid_searches": sum(row["hybrid_citations"] is not None for row in rows),
        "ms": quantiles(row["ms"] for row in rows),
        "resolved_ms": quantiles(row["ms"] for row in rows if not row["missing"]),
    }


def run_suite(encoder, corpus, gold, workers):
    detailed, timing, manifests = [], [], []
    for dataset in (*historical(corpus, gold), *stress()):
        print(f"Benchmark {dataset.manifest.get('id', dataset.snapshot.document_id)}", file=sys.stderr, flush=True)
        flow = dataset.workflow(encoder)
        manifests.append(dataset.manifest)
        for arm in ARMS:
            first = dataset.cases[0]
            capture(flow, arm, first, dataset.complete)
        for i, case in enumerate(dataset.cases):
            shift = i % len(ARMS)
            for arm in ARMS[shift:] + ARMS[:shift]:
                detailed.append(capture(flow, arm, case, dataset.complete))
        if dataset.cases[0].group == "stress":
            continue
        # Homogeneous bursts per arm and resolver, same arrival order for all arms.
        for group in ("oracle", "text"):
            cases = [case for case in dataset.cases if case.group == group]
            for i in range(len(ARMS)):
                arm = ARMS[(len(manifests) + i) % len(ARMS)]

                def measure(case, submitted, guarded):
                    token = SERIALIZE_ENCODER.set(guarded)
                    try:
                        result = capture(flow, arm, case, dataset.complete)
                    finally:
                        SERIALIZE_ENCODER.reset(token)
                    return {name: result[name] for name in (
                        "id", "doc", "group", "arm", "ms", "correct", "outcome", "reason",
                        "gate_reasons", "value", "unit", "citations", "missing", "complete_catalog", "search_error",
                    )} | {"queued_ms": round(ms(submitted), 4), "guarded": guarded}

                # Only the hybrid arm needs a second pass to isolate shared encoder access.
                for guarded in ((False, True) if arm == "hybrid_scope" else (False,)):
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futures = [pool.submit(measure, case, perf_counter_ns(), guarded) for case in cases]
                        timing.extend(future.result() for future in futures)
    return detailed, timing, manifests


def validate(detailed, concurrent):
    observed = {(row["group"], row["doc"], row["id"], row["arm"]): row for row in detailed}
    for arm in ARMS:
        oracle = [row for row in detailed if row["group"] == "oracle" and row["arm"] == arm]
        if len(oracle) != 87 or not all(row["correct"] for row in oracle):
            raise AssertionError(f"{arm}: historical oracle regression")
        for control in ("visible-conflict-in-incomplete", "conflict-below-top8", "partial-label-below-top8",
                        "conflict-over-token-limit", "partial-over-cell-limit"):
            row = observed["stress", "lab-stress", control, arm]
            if row["outcome"] != "abstain":
                raise AssertionError(f"{arm}: veto lost in {control}")
    for control in ("token-limit", "cell-limit", "equivalents-over-cell-limit"):
        row = observed["stress", "lab-stress", control, "catalog_compact"]
        if not (row["correct"] and row["tokens"] <= CONFIG.packet_tokens
                and len(row["citations"]) == 1 and row["checked_on_overflow"] == row["candidates"]):
            raise AssertionError(f"Unverified or over-budget compaction in {control}")
    for row in concurrent:
        if row["arm"] == "hybrid_scope" and not row["guarded"]:
            # Preserve the unmodified workflow's concurrent behavior as evidence.
            continue
        baseline = observed[row["group"], row["doc"], row["id"], row["arm"]]
        for field in ("correct", "outcome", "reason", "gate_reasons", "value", "unit", "citations", "missing"):
            if row[field] != baseline[field]:
                raise AssertionError(f"Concurrent result changed: {row['arm']}/{row['doc']}/{row['id']}/{field}")


def dump_lines(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--cold-repeats", type=int, default=6)
    parser.add_argument("--cold-arm", choices=ARMS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.cold_arm is None and (args.output is None or args.workers < 2 or args.cold_repeats < 1):
        parser.error("Provide --output, at least two workers and at least one cold repetition")
    corpus = SCOPE54 / "manifest.json"
    gold_path = SCOPE54 / "gold.json"
    gold = json.loads(gold_path.read_bytes())
    if args.cold_arm:
        start = perf_counter_ns()
        encoder = BenchmarkEncoder(model_path=args.model_path)
        model_ms = ms(start)
        dataset, = historical(corpus, gold, cold=True)
        index_start = perf_counter_ns()
        flow = dataset.workflow(encoder)
        index_ms = ms(index_start)
        result = capture(flow, args.cold_arm, dataset.cases[0], dataset.complete)
        print(json.dumps({**result, "model_ms": model_ms, "index_catalog_graph_ms": index_ms}))
        return
    if sha(args.model_path / "model.safetensors") != WEIGHTS:
        raise ValueError("Expected the frozen BGE weights")
    encoder = BenchmarkEncoder(model_path=args.model_path)
    detailed, concurrent, manifests = run_suite(encoder, corpus, gold, args.workers)
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    for group in ("oracle", "text", "stress"):
        dump_lines(output / f"{group}.jsonl", [row for row in detailed if row["group"] == group])
    dump_lines(output / "concurrent.jsonl", concurrent)
    dump_lines(output / "manifest.jsonl", manifests)
    validate(detailed, concurrent)
    cold = []
    for rep in range(args.cold_repeats):
        shift = rep % len(ARMS)
        for arm in ARMS[shift:] + ARMS[:shift]:
            print(f"Cold {rep + 1}/{args.cold_repeats} {arm}", file=sys.stderr, flush=True)
            start = perf_counter_ns()
            raw = subprocess.check_output(
                [sys.executable, "-m", "examples.run_scope_catalog_ablation4", "--model-path",
                 str(args.model_path), "--cold-arm", arm], text=True,
            )
            subprocess_ms = ms(start)
            row = json.loads(raw)
            if not row["correct"] or row["outcome"] != "answer":
                raise AssertionError(f"Cold run changed decision for {arm}: {row}")
            cold.append(row | {"rep": rep, "subprocess_ms": round(subprocess_ms, 4)})
            dump_lines(output / "cold.jsonl", cold)
    summary = {
        "schema": "aegis-scope-catalog-ablation4-v1", "corpus_sha256": sha(corpus), "gold_sha256": sha(gold_path),
        "weights_sha256": WEIGHTS, "model": BGE_MODEL, "revision": BGE_REVISION,
        "python": platform.python_version(), "langgraph": version("langgraph"), "torch": version("torch"),
        "transformers": version("transformers"), "sentence_transformers": version("sentence-transformers"),
        "cpu": platform.machine(), "logical_cpus_available": len(os.sched_getaffinity(0)),
        "thread_env": {key: os.getenv(key) for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "TOKENIZERS_PARALLELISM")},
        "workers": args.workers, "cold_case": COLD_CASE, "search_config": asdict(CONFIG),
        "policy": asdict(DEMO_POLICY), "budget": asdict(WORKFLOW_BUDGET), "resolver": ScopeResolver.version,
        "by_arm": {},
    }
    for arm in ARMS:
        rows = [row for row in detailed if row["arm"] == arm]
        groups = {name: [row for row in rows if row["group"] == name] for name in ("oracle", "text", "stress")}
        for name in ("oracle", "text"):
            groups[f"{name}_incomplete_catalog"] = [row for row in groups[name] if not row["complete_catalog"]]
        summary["by_arm"][arm] = {
            **{name: summarize(group) for name, group in groups.items()},
            "concurrent": {
                f"{group}{'_serialized_encoder' if guarded else ''}": {
                    **{clock: quantiles(row[clock] for row in subset) for clock in ("ms", "queued_ms")},
                    "correct": sum(row["correct"] for row in subset),
                    "errors": dict(Counter(row["search_error"] or row["reason"]
                                           for row in subset if row["outcome"] == "error")),
                    "failed_ids": [f"{row['doc']}/{row['id']}" for row in subset if row["outcome"] == "error"],
                }
                for group in ("oracle", "text")
                for guarded in ((False, True) if arm == "hybrid_scope" else (False,))
                if (subset := [row for row in concurrent
                               if row["arm"] == arm and row["group"] == group and row["guarded"] == guarded])
            },
            "cold": {clock: quantiles(row[clock] for row in cold if row["arm"] == arm)
                     for clock in ("ms", "model_ms", "index_catalog_graph_ms", "subprocess_ms")},
        }
    (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
