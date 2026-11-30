"""Trace the historical scoped route and independent retrieval/repair diagnostics without labels."""

import argparse
import hashlib
import json
from dataclasses import asdict, replace
from time import perf_counter_ns

from aegis.evidence import _check_cell
from aegis.retrieval import SearchMode, _tokens, reciprocal_rank_fusion, render_fragment
from aegis.scope_resolution import _normalize
from aegis.workflow import Request, SystemMode, TextStrategy, Workflow
from examples.run_concept_hypothesis_a import ConceptRanker, strong_lead
from examples.run_lookup import DEMO_POLICY, FIXTURES
from examples.run_scope54 import SCOPE54, build_encoder, collection_manifest, iter_documents, load_corpus
from examples.run_scope553a import CONFIG
from examples.run_scope553d1 import MIN_SHARED_TERMS, _repair_record, _terms, repair_concept
from examples.run_scope553d2 import check_intent
from examples.run_workflow import WORKFLOW_BUDGET, describe_run, fixture_planner


PROBES = {
    "diameter": "What is the diameter of Venus in km?",
    "diameters": "What is the diameters of Venus in km?",
    "noons": "How long, in hours, between successive local noons on Venus?",
    "noon": "How long, in hours, between successive local noon on Venus?",
}
for concept, phrase in (("paraphrase", "closest approach"), ("literal", "perihelion")):
    for notation, unit in (("words", "million km"), ("caret", "10^6 km"),
                           ("superscript", "10⁶ km"), ("unscaled", "km")):
        PROBES[f"{concept}-{notation}"] = f"In {unit}, what is the {phrase} of Uranus to the Sun?"


# Fixed lexical probes. Measure the named resolver field only.
INFLECTIONS = {
    "nasa-metric": [("concept", "diameter", "diameters"), ("concept", "orbital period", "orbital periods"),
                    ("concept", "density", "densities"), ("unit", "hour", "hours"),
                    ("unit", "kilometer", "kilometers")],
    "juniper-maintenance": [("concept", "boom pin diameter", "boom pin diameters"),
                            ("concept", "lifting eye diameter", "lifting eye diameters")],
    "meridian-agreements": [("concept", "appeal window", "appeal windows"),
                            ("concept", "cancellation notice", "cancellation notices"),
                            ("unit", "day", "days")],
}


def morphology(doc_id, resolver):
    for field, singular, plural in INFLECTIONS.get(doc_id, ()):
        values = {}
        for form in (singular, plural):
            question = f"Look up the entry for '{form}'." if field == "concept" else f"Give the value in {form}."
            item = next(x for x in resolver.resolve(question).fields if x.field == field)
            values[form] = {"question": question, "field_result": asdict(item)}
        yield {"type": "morphology", "document": doc_id, "field": field,
               "singular": singular, "plural": plural, "observations": values}


def coordinate(address):
    return f"{address.page}/{address.line}/{address.column}"


def elapsed(start):
    return (perf_counter_ns() - start) / 1_000_000


def packet(trace):
    return {
        "seeds": [coordinate(address) for address in trace.seeds],
        "citations": [coordinate(span.address) for span in trace.citations],
        "tokens": trace.packet_tokens,
        "excluded": [asdict(item) for item in trace.packet_exclusions],
    }


def fusion_table(trace, k):
    """Attach the two scores to the fused candidates in the actual tie-broken order."""
    branches = [{hit.address: (pos, hit.score) for pos, hit in enumerate(arm, 1)}
                for arm in (trace.bm25, trace.bge)]
    rows = []
    for pos, hit in enumerate(trace.fused, 1):
        row = {"cell": coordinate(hit.address), "rrf_rank": pos, "rrf_score": hit.score}
        for name, branch, expected in zip(("bm25", "bge"), branches,
                                          (hit.bm25_rank, hit.bge_rank), strict=True):
            rank, score = branch.get(hit.address, (None, None))
            if rank != expected:
                raise ValueError("Inconsistent branch rank")
            row[name] = {"rank": rank, "score": score, "contribution": 1 / (k + rank) if rank else 0}
        if abs(hit.score - row["bm25"]["contribution"] - row["bge"]["contribution"]) > 1e-12:
            raise ValueError("RRF score differs from its components")
        rows.append(row)
    return rows


class ObservedWorkflow(Workflow):
    """Keep both invocations when the scoped continuation replaces the first gate result."""

    def _invoke(self, state, started_ns):
        run = super()._invoke(state, started_ns)
        self.invocations.append(run)
        return run


def observe_route(workflow, resolver, question, strategy):
    workflow.invocations = []
    start = perf_counter_ns()
    observed = workflow.run_text(question, WORKFLOW_BUDGET, resolver, strategy=strategy)
    wall_ms = elapsed(start)
    request = Request(question, observed.resolution.spec, SystemMode.AEGIS, WORKFLOW_BUDGET)
    invocations = []
    for run in workflow.invocations:
        data = describe_run("audit", request, run)
        stages = {key: data[key] for key in (
            "events", "initial_verification", "final_verification", "evidence",
            "outcome", "reason", "fact", "navigation",
        )}
        stages["cell_checks"] = {
            coordinate(span.address): _check_cell(request.spec.scope, workflow.index.snapshot.resolve(span))
            for span in run.evidence if not request.spec.scope.missing_fields()
        }
        stages["scope_packet"] = asdict(run.scope_packet) if run.scope_packet else None
        # The continuation may carry the old trace; log the search only where it ran.
        if run.hybrid and not invocations:
            stages["hybrid"] = {"ranking": fusion_table(run.hybrid, CONFIG.rrf_k),
                                "packet": packet(run.hybrid), "ms": run.hybrid.retrieval_ms}
        invocations.append(stages)
    return observed.resolution, {"wall_ms": wall_ms, "invocations": invocations}


def forced_search(index, question, entity, offset):
    modes = list(SearchMode)
    traces = {mode: index.search(question, mode, entity=entity)
              for mode in modes[offset:] + modes[:offset]}
    hybrid = traces[SearchMode.HYBRID]
    if hybrid.bm25 != traces[SearchMode.BM25].bm25 or hybrid.bge != traces[SearchMode.BGE].bge:
        raise ValueError("Independent and fused branch inputs differ")
    variants = {}
    for name, config in (("rrf_k10", replace(CONFIG, rrf_k=10)),
                         ("candidate_k8", replace(CONFIG, candidate_k=8)),
                         ("seed_k16", replace(CONFIG, seed_k=16))):
        ranking = reciprocal_rank_fusion(hybrid.bm25[:config.candidate_k],
                                        hybrid.bge[:config.candidate_k], config.rrf_k)
        variant = index.repack_hybrid(replace(hybrid, fused=ranking), config.seed_k)
        variants[name] = packet(variant)
    return traces, {
        "entity_filter": entity, "ranking": fusion_table(hybrid, CONFIG.rrf_k),
        "arms": {mode: packet(trace) | {"elapsed_ms": trace.retrieval_ms}
                 for mode, trace in traces.items()},
        "dense_exclusions": [asdict(item) for item in hybrid.dense_exclusions],
        "hybrid_ms": {name: getattr(hybrid, name + "_ms") for name in ("bm25", "bge", "fusion", "packing")},
        "one_change_packets": variants,
    }


def observe_case(workflow, resolver, case, offset, ranker=None):
    question = case["text"]
    strategies = [TextStrategy.SCOPED_READ, TextStrategy.SCOPE_ONLY]
    if offset % 2:
        strategies.reverse()
    routes = {}
    for strategy in strategies:
        resolution, routes[strategy] = observe_route(workflow, resolver, question, strategy)
    scope = resolution.spec.scope
    snapshot = workflow.index.snapshot
    traces, forced = forced_search(workflow.index, question, scope.entity, offset % len(SearchMode))
    bge_packet = traces[SearchMode.BGE].citations
    start = perf_counter_ns()
    repair = repair_concept(question, resolution, snapshot, bge_packet, intent_guard=check_intent)
    repair_ms = elapsed(start)
    record = {
        "type": "case", "id": case["id"], "document": snapshot.document_id, "question": question,
        "normalized": _normalize(question), "bm25_tokens": _tokens(question), "scope": asdict(scope),
        "resolution": [asdict(field) for field in resolution.fields], "routes": routes,
        "forced": forced, "d2": _repair_record(repair), "repair_ms": repair_ms,
        "repair_question_terms": sorted(_terms(question) - {
            term for value in asdict(scope).values() if value for term in _terms(value)
        }),
    }
    if ranker is not None:
        labels = {cell.scope.concept for span in bge_packet if (cell := snapshot.resolve(span))
                  and replace(cell.scope, concept=None) == scope and cell.scope.concept}
        candidates = ranker.rank(question, scope, labels, catalog=True)
        record["enriched_catalog"] = {"ranking": [asdict(item) for item in candidates],
                                      "strong_lead": strong_lead(candidates)}
    return record


def run(encoder_name, offline):
    corpus_path = SCOPE54 / "manifest.json"
    corpus, digest = load_corpus(corpus_path)
    encoder, load_ms = build_encoder(encoder_name, offline)
    description_file = FIXTURES / "concept-descriptions/source-terms.json"
    raw = description_file.read_bytes()
    yield collection_manifest(corpus, digest, CONFIG, encoder, load_ms) | {
        "schema": "aegis-retrieval-node-audit-v1", "strategies": ["scoped_read", "scope_only"],
        "min_shared_terms": MIN_SHARED_TERMS, "descriptions_sha256": hashlib.sha256(raw).hexdigest(),
        "base_commit": "687eba30cd5ca5ded7a5870002775ca503439f4a",
    }
    for manifest, baseline, resolver, cases in iter_documents(corpus_path, corpus, encoder, CONFIG):
        index = baseline.index
        workflow = ObservedWorkflow(index, DEMO_POLICY, planner=fixture_planner, scope_catalog=baseline.scope_catalog)
        yield manifest | {
            "bm25_build_ms": index.bm25_build_ms,
            "cells": {coordinate(cell.address): {"scope": asdict(cell.scope), "value": cell.text,
                                                 "tokens": _tokens(render_fragment(cell).text)}
                      for cell in index.snapshot.cells},
        }
        for i, case in enumerate(cases):
            yield observe_case(workflow, resolver, case, i)
        yield from morphology(manifest["document_id"], resolver)
        if manifest["document_id"] == "nasa-metric":
            terms = json.loads(raw)["documents"]["nasa-metric"]["concepts"]
            ranker = ConceptRanker(index.snapshot, {label: item["terms"] for label, item in terms.items()})
            for i, (name, question) in enumerate(PROBES.items()):
                yield observe_case(workflow, resolver, {"id": name, "text": question}, i, ranker) | {"type": "probe"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder", choices=("bge", "fixture"), default="bge")
    parser.add_argument("--offline-encoder", action="store_true")
    args = parser.parse_args()
    for row in run(args.encoder, args.offline_encoder):
        print(json.dumps(row, separators=(",", ":"), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
