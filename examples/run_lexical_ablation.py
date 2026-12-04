"""Replay frozen evidence while varying one D.2 interpretation rule at a time."""

import argparse
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from aegis.bge import BGEEncoder
from aegis.evidence import CellAddress, QuerySpec
from aegis.retrieval import RetrievalIndex, ScopeCatalog, SearchMode, SearchTrace
from aegis.scope_resolution import (
    FieldResolution,
    ResolutionBasis,
    ScopeResolution,
    ScopeResolver,
    _normalize,
)
from aegis.workflow import TextStrategy
from examples import run_scope553d1 as repair_module
from examples.evaluate_retrieval_audit import outcome, repaired
from examples.run_lookup import DEMO_POLICY, FIXTURES, load_snapshot
from examples.run_retrieval_audit import (
    CONFIG,
    INFLECTIONS,
    ObservedWorkflow,
    coordinate,
    morphology,
    observe_route,
    packet,
)
from examples.run_scope54 import SCOPE54, load_corpus, load_questions
from examples.run_scope553d1 import _repair_record
from examples.run_scope553d2 import check_intent
from examples.run_workflow import fixture_planner

BANK = FIXTURES / "lexical_ablation"
ARMS = ("d2", "concept_inflection", "explicit_scale", "one_shared_term")
QUESTION_SHA = "618e6f7ce1c2484fabd1a5256df3bbb3580d09703e8ddaa378f41610f47e37fd"
CORPUS_SHA = "0fa45e66e7691528fbaf2492189e6c319fa07a5111b6ff21f13274491eae0783"
SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"
SUP_NUMERALS = str.maketrans(SUP + "⁺⁻", "0123456789+-")
WORD_EXPONENT = {"thousand": 3, "million": 6, "billion": 9, "trillion": 12}
BASE = r"kilomet(?:er|re)s?|kilograms?|km|kg"
SCALED_UNIT = re.compile(
    rf"(?<![\w^])(?:[×x]\s*)?10(?:\s*\^\s*(?P<caret>[+-]?\d{{1,3}})"
    rf"|(?P<sup>[⁺⁻]?[{SUP}]{{1,3}}))\s*(?P<power_base>{BASE})(?![\w/])"
    rf"|(?<!\w)(?P<word>thousand|million|billion|trillion)s?(?:\s+of)?\s+"
    rf"(?P<word_base>{BASE})(?![\w/])",
    re.IGNORECASE,
)


class ConceptInflectionResolver(ScopeResolver):
    def __init__(self, snapshot, document_id):
        super().__init__(snapshot)
        concepts = {cell.scope.concept for cell in snapshot.cells}
        aliases = [
            (re.compile(rf"(?<!\S){re.escape(_normalize(plural))}(?!\S)"), singular)
            for field, singular, plural in INFLECTIONS.get(document_id, ())
            if field == "concept" and singular in concepts
        ]
        self._patterns["concept"] += tuple(aliases)


def canonical_scale(match):
    if match["word"]:
        exponent = WORD_EXPONENT[match["word"].casefold()]
        unit = match["word_base"]
    else:
        exponent = int(match["caret"] or match["sup"].translate(SUP_NUMERALS))
        unit = match["power_base"]
    base = (
        "kg"
        if unit.casefold() == "kg" or unit.casefold().startswith("kilogram")
        else "km"
    )
    return f"10^{exponent} {base}"


class ExplicitScaleResolver(ScopeResolver):
    def __init__(self, snapshot):
        super().__init__(snapshot)
        self.catalog_units = {cell.scope.unit for cell in snapshot.cells}

    def resolve(self, question):
        baseline = super().resolve(question)
        inferred = next(field for field in baseline.fields if field.field == "unit")
        if inferred.basis is ResolutionBasis.UNSUPPORTED_EXPRESSION:
            return baseline
        canonical = {canonical_scale(match) for match in SCALED_UNIT.finditer(question)}
        if not canonical:
            return baseline
        unknown = canonical - self.catalog_units
        if unknown:
            unit = FieldResolution(
                "unit",
                ResolutionBasis.UNRECOGNIZED,
                candidates=tuple(sorted(canonical)),
            )
        else:
            transformed = SCALED_UNIT.sub(canonical_scale, question)
            unit = self._resolve_field("unit", _normalize(transformed))
        scope = replace(baseline.spec.scope, unit=unit.value)
        return ScopeResolution(
            QuerySpec(scope),
            tuple(
                unit if field.field == "unit" else field for field in baseline.fields
            ),
        )


def span_address(value):
    return CellAddress(*(int(x) for x in value.split("/")))


class FrozenPacketIndex(RetrievalIndex):
    """Provide the original per-question packets to every arm, even if scope changes."""

    def __init__(self, snapshot, encoder, *, build_dense):
        super().__init__(snapshot, encoder if build_dense else None, config=CONFIG)
        if not build_dense:
            self._count_tokens = encoder.count_tokens
            self.tokenizer_id = encoder.tokenizer_id

    def recover(self, text, entity):
        return {
            mode: super(FrozenPacketIndex, self).search(text, mode, entity=entity)
            for mode in (SearchMode.BGE, SearchMode.HYBRID)
        }

    def restore(self, record):
        return {
            mode: SearchTrace(
                seeds=tuple(span_address(addr) for addr in row["seeds"]),
                citations=tuple(
                    self.snapshot.cite(span_address(addr)) for addr in row["citations"]
                ),
                packet_tokens=row["tokens"],
            )
            for mode, row in record["forced"]["arms"].items()
            if mode != SearchMode.BM25
        }

    def bind(self, text, entity, traces):
        self.bound = text, entity, traces
        self.violations = []

    def search(self, text, mode, *, entity=None):
        expected_text, expected_entity, traces = self.bound
        if (text, entity) != (expected_text, expected_entity) or mode not in traces:
            self.violations.append((text, entity, mode))
            raise ValueError("The workflow requested a different ranking")
        return traces[mode]


def infer_arm(flow, question, resolver, packet_bge, minimum):
    resolution, route = observe_route(
        flow, resolver, question, TextStrategy.SCOPED_READ
    )
    scope = asdict(resolution.spec.scope)
    with patch.object(repair_module, "MIN_SHARED_TERMS", minimum):
        repair = _repair_record(
            repair_module.repair_concept(
                question,
                resolution,
                flow.index.snapshot,
                packet_bge,
                intent_guard=check_intent,
            )
        )
    row = {"scope": scope, "d2": repair, "routes": {"scoped_read": route}}
    output = repaired(row, outcome(row, "scoped_read"))
    if flow.index.violations or output["outcome"] == "error":
        raise RuntimeError(f"Unpaired ranking request or graph error: {question!r}")
    return {
        "scope": scope,
        "fields": [asdict(field) for field in resolution.fields],
        "repair": repair,
        "output": output,
        "graph_gate": route["invocations"][-1]["initial_verification"],
        "graph_evidence": route["invocations"][-1]["evidence"],
    }


def emit(row):
    print(
        json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        flush=True,
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_inputs(args):
    control_rows = [
        json.loads(line) for line in args.control_raw.read_bytes().splitlines()
    ]
    header = control_rows[0]
    if header["corpus_sha256"] != CORPUS_SHA or any(
        "evaluation" in row or "reference" in row for row in control_rows
    ):
        raise ValueError(
            "Expected the reference-free retrieval audit for the frozen control"
        )
    originals = {
        (row["document"], row["id"], row["type"]): row
        for row in control_rows
        if row["type"] in {"case", "probe"}
    }
    manifests = {
        row["document_id"]: row for row in control_rows if row["type"] == "manifest"
    }
    raw_questions = args.questions.read_bytes()
    if sha(raw_questions) != QUESTION_SHA:
        raise ValueError("Unexpected ablation questions")
    bank = defaultdict(list)
    for question in json.loads(raw_questions)["cases"]:
        bank[question["document"]].append(question)
    return originals, manifests, bank


def replay(args):
    originals, manifests, bank = read_inputs(args)
    corpus_path = SCOPE54 / "manifest.json"
    corpus, corpus_sha = load_corpus(corpus_path)
    if corpus_sha != CORPUS_SHA:
        raise ValueError("The corpus changed")
    encoder = BGEEncoder(local_files_only=True)
    emit(
        {
            "type": "collection",
            "schema": "aegis-lexical-ablation-v1",
            "corpus_sha256": corpus_sha,
            "question_sha256": QUESTION_SHA,
            "control_raw_sha256": sha(args.control_raw.read_bytes()),
            "encoder": encoder.tokenizer_id,
            "config": asdict(CONFIG),
            "policy": asdict(DEMO_POLICY),
            "arms": ARMS,
            "api_calls": 0,
        }
    )
    for doc in corpus["documents"]:
        doc_id = doc["id"]
        snapshot = load_snapshot(corpus_path.parent / doc["document"])
        questions, question_sha = load_questions(corpus_path.parent / doc["questions"])
        manifest = manifests[doc_id]
        if (
            snapshot.sha256 != manifest["snapshot_sha256"]
            or question_sha != manifest["questions_sha256"]
            or [q["id"] for q in questions] != manifest["case_ids"]
        ):
            raise ValueError(f"Unexpected document inputs: {doc_id}")
        live_queries = any(q["group"] != "directed" for q in bank[doc_id])
        index = FrozenPacketIndex(snapshot, encoder, build_dense=live_queries)
        flow = ObservedWorkflow(
            index,
            DEMO_POLICY,
            planner=fixture_planner,
            scope_catalog=ScopeCatalog(snapshot, complete=doc["scope_complete"]),
        )
        baseline = ScopeResolver(snapshot)
        resolvers = {
            "d2": baseline,
            "concept_inflection": ConceptInflectionResolver(snapshot, doc_id),
            "explicit_scale": ExplicitScaleResolver(snapshot),
            "one_shared_term": baseline,
        }
        jobs = [
            {"id": q["id"], "question": q["text"], "group": "historical"}
            for q in questions
        ] + bank[doc_id]
        emit(
            {"type": "manifest", "document": doc_id, "snapshot_sha256": snapshot.sha256}
        )
        for item in jobs:
            q = item["question"]
            group = item["group"]
            original = originals.get(
                (doc_id, item["id"], "case" if group == "historical" else "probe")
            )
            scope = baseline.resolve(q).spec.scope
            if original:
                if (
                    original["question"] != q
                    or original["forced"]["entity_filter"] != scope.entity
                ):
                    raise ValueError(
                        f"Frozen packet belongs to different inputs: {doc_id}/{item['id']}"
                    )
                traces = index.restore(original)
                packages = {
                    str(mode): original["forced"]["arms"][mode] for mode in traces
                }
            else:
                traces = index.recover(q, scope.entity)
                packages = {str(mode): packet(trace) for mode, trace in traces.items()}
            index.bind(q, scope.entity, traces)
            arms = {
                arm: infer_arm(
                    flow,
                    q,
                    resolvers[arm],
                    traces[SearchMode.BGE].citations,
                    1 if arm == "one_shared_term" else 2,
                )
                for arm in ARMS
            }
            if group == "historical" and (
                arms["d2"]["scope"] != original["scope"]
                or json.dumps(arms["d2"]["repair"], sort_keys=True)
                != json.dumps(original["d2"], sort_keys=True)
                or arms["d2"]["output"]
                != repaired(original, outcome(original, "scoped_read"))
            ):
                raise ValueError(f"D.2 replay changed: {doc_id}/{item['id']}")
            emit(
                item
                | {
                    "type": "case",
                    "document": doc_id,
                    "snapshot_sha256": snapshot.sha256,
                    "ranking_origin": "frozen_d2" if original else "bge-live",
                    "packets": packages,
                    "arms": arms,
                }
            )
        if doc_id in INFLECTIONS:
            outputs = {
                arm: list(morphology(doc_id, resolver))
                for arm, resolver in resolvers.items()
            }
            for i, control in enumerate(outputs["d2"]):
                emit(
                    control
                    | {
                        "arms": {
                            arm: data[i]["observations"]
                            for arm, data in outputs.items()
                        }
                    }
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-raw", type=Path, required=True)
    parser.add_argument("--questions", type=Path, default=BANK / "questions.json")
    replay(parser.parse_args())


if __name__ == "__main__":
    main()
