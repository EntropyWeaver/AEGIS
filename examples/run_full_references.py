"""Evaluate explicit reference questions over hashed full HTML documents."""

import argparse
import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import astuple, dataclass
from pathlib import Path
from time import perf_counter_ns
from urllib.parse import unquote

from lxml import html

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, QuerySpec, ReferenceEdge
from aegis.evidence import SourceCell, ValueKind
from aegis.lookup import evaluate_lookup
from aegis.retrieval import RetrievalIndex, ScopeCatalog, ScopePacketStatus, SearchConfig
from aegis.routing import Route
from examples.evaluate_read_ablation5 import quantiles
from examples.run_lookup import DEMO_BUDGET, DEMO_POLICY, FIXTURES

BANK = FIXTURES / "full_references"
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
NUMBER_WORDS = dict(zip("zero one two three four five six seven eight nine ten".split(), range(11)))
NUMBER = r"\d+|" + "|".join(NUMBER_WORDS)
# Match documented quantities in prose, independently of any question or annotation.
PATTERNS = (
    ("minimum", re.compile(
        rf"\bat least (?P<number>{NUMBER}) (?:consecutive )?(?P<unit>backtick characters)\b", re.I)),
    ("maximum", re.compile(
        rf"\bup to (?P<number>{NUMBER}) (?P<unit>spaces) of indentation\b", re.I)),
    ("maximum", re.compile(
        rf"\b\d+[–-](?P<number>{NUMBER}) unescaped (?P<unit># characters)\b", re.I)),
    ("count", re.compile(
        rf"\b(?:provides|there are|one of) (?P<number>{NUMBER}) "
        r"(?P<unit>[a-z]+(?:[- ](?:[a-z]+[- ]){0,3})?(?:styles|methods|variants)|kinds)\b", re.I)),
)
QUESTION = re.compile(
    r'(?:In “(?P<origin>[^”]+)”, follow the reference labeled “(?P<label>[^”]+)”\. )?'
    r'What is the (?P<concept>minimum|maximum|count) of (?P<unit>[^?]+) in “(?P<section>[^”]+)”\?',
    re.I,
)


def text_of(element):
    return " ".join(element.text_content().split())


def normalize(value):
    return " ".join(value.casefold().split())


def heading_name(element):
    return normalize(re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", text_of(element)))


@dataclass(frozen=True)
class Link:
    address: CellAddress
    heading: str
    label: str
    fragment: str


@dataclass(frozen=True)
class Parsed:
    index: RetrievalIndex
    catalog: ScopeCatalog
    links: tuple[Link, ...]
    fragment_sections: dict[str, str]
    fragment_titles: dict[str, tuple[str, str]]
    stats: dict


def apply_mutation(root, mutation, variant):
    links = [
        a for a in root.xpath("//p//a[@href=$href]", href=mutation["href"])
        if a.sourceline == mutation["origin_line"] and normalize(text_of(a)) == normalize(mutation["label"])
    ]
    if len(links) != 1:
        raise ValueError(f"Mutation expected exactly one link, got {len(links)}")
    a = links[0]
    if variant == "removed":
        del a.attrib["href"]
        return
    decoy = mutation["decoy_href"]
    if "new_fragment_line" in mutation:
        paragraphs = [p for p in root.xpath("//p") if p.sourceline == mutation["new_fragment_line"]]
        if len(paragraphs) != 1 or paragraphs[0].get("id"):
            raise ValueError("Expected one paragraph without an ID for the control")
        paragraphs[0].set("id", decoy[1:])
    if not root.xpath("//*[@id=$anchor]", anchor=decoy[1:]):
        raise ValueError("Decoy target missing")
    if variant == "redirected":
        a.set("href", decoy)
    elif variant == "ambiguous":
        duplicate = copy.deepcopy(a)
        duplicate.attrib.pop("id", None)
        duplicate.set("href", decoy)
        a.addnext(duplicate)
    else:
        raise ValueError(f"Unknown mutation: {variant}")


def parse_document(family, raw, *, mutation=None, variant=None):
    root = html.fromstring(raw.decode("utf-8"))
    if mutation:
        apply_mutation(root, mutation, variant)
    body = root.find("body")
    if body is None:
        raise ValueError("Expected complete HTML with body")
    slots = Counter()
    cells, links = [], []
    ids = defaultdict(list)
    paragraph_cells = defaultdict(list)
    heading_cells = defaultdict(list)
    heading = None
    paragraphs = 0

    def add(element, text, concept, section, unit):
        line = element.sourceline
        slots[line] += 1
        address = CellAddress(1, line, slots[line])
        scope = LookupScope(family, concept, "published", section, unit, ValueKind.VALUE)
        cells.append(SourceCell(address, text, scope))
        return address

    for element in body.iter():
        if element.get("id"):
            ids[element.get("id")].append(element)
        if element.tag in HEADINGS and element.get("id"):
            heading = element
        if heading is None:
            continue
        section = heading_name(heading)
        if element.tag == "p":
            paragraphs += 1
            for concept, pattern in PATTERNS:
                for hit in pattern.finditer(text_of(element)):
                    number = hit["number"].lower()
                    unit = normalize(hit["unit"]).replace("# characters", "hash characters")
                    address = add(element, str(NUMBER_WORDS.get(number, number)), concept, section, unit)
                    paragraph_cells[element].append(address)
                    heading_cells[heading].append(address)
        elif element.tag == "a" and element.get("href", "").startswith("#") and element.xpath("ancestor::p"):
            label = text_of(element)
            if label:
                fragment = unquote(element.get("href")[1:])
                address = add(element, f"{label} → #{fragment}", "reference", section, "link")
                links.append(Link(address, section, normalize(label), fragment))

    cells_by_address = {cell.address: cell for cell in cells}
    destinations, sections, titles = {}, {}, {}
    for fragment, elements in ids.items():
        if len(elements) != 1:
            continue
        element = elements[0]
        if element.tag in HEADINGS:
            targets = heading_cells[element]
            title = ("section", heading_name(element))
        elif element.tag == "div" and not text_of(element) and element.getnext() is not None:
            sibling = element.getnext()
            targets = heading_cells[sibling] if sibling.tag in HEADINGS else ()
            title = ("section", heading_name(sibling))
        else:
            paragraphs_at_anchor = [element] if element.tag == "p" else element.xpath("ancestor::p[1]")
            targets = paragraph_cells[paragraphs_at_anchor[0]] if paragraphs_at_anchor else ()
            title = ("definition", normalize(text_of(element))) if element.tag == "a" else ("passage", fragment)
        if targets:
            titles[fragment] = title
            destinations[fragment] = targets
            sections[fragment] = cells_by_address[targets[0]].scope.section

    edges = tuple(ReferenceEdge(link.address, target)
                  for link in links for target in destinations.get(link.fragment, ()))
    snapshot = DocumentSnapshot(family, tuple(cells), edges)
    index = RetrievalIndex(snapshot, config=SearchConfig())
    return Parsed(index, ScopeCatalog(snapshot), tuple(links), sections, titles, {
        "paragraphs_parsed": paragraphs, "internal_prose_links": len(links),
        "numeric_facts": len(cells) - len(links), "reference_edges": len(edges),
    })


def decide(document, family, question, *, expected_target=None):
    result = {"outcome": "abstain", "reason": "unsupported_question", "origin": None,
              "fragment": None, "observed": [], "packed": [], "cited": [], "value": None,
              "packet_tokens": 0, "edge": [], "origin_candidates": []}
    match = QUESTION.fullmatch(question)
    if not match:
        return result
    scope = LookupScope(family, normalize(match["concept"]), "published",
                        normalize(match["section"]), normalize(match["unit"]), ValueKind.VALUE)
    index = document.index
    reference = None
    if match["origin"]:
        candidates = [link for link in document.links
                      if (link.heading, link.label) == (normalize(match["origin"]), normalize(match["label"]))]
        result["origin_candidates"] = [astuple(link.address) for link in candidates]
        if len(candidates) != 1:
            return result | {"reason": "reference_ambiguous" if candidates else "reference_unresolved"}
        link = candidates[0]
        reference = link.address
        targets = document.index.snapshot.reference_targets(reference)
        result.update(origin=astuple(reference), fragment=link.fragment,
                      edge=[astuple(a) for a in sorted(targets)])
        if expected_target is not None and document.fragment_titles.get(link.fragment) != expected_target:
            return result | {"reason": "reference_anchor_mismatch"}
        if document.fragment_sections.get(link.fragment) != scope.section:
            return result | {"reason": "reference_target_mismatch"}
    observed = document.catalog.candidates(scope)
    if reference is not None:
        observed = tuple(dict.fromkeys((reference, *observed)))
    packet = index.pack_scope(document.catalog, scope, max_cells=index.config.seed_k, reference=reference)
    checked = evaluate_lookup(QuerySpec(scope, reference), index.snapshot, packet.citations, DEMO_BUDGET, DEMO_POLICY)
    result.update(observed=[astuple(a) for a in observed],
                  packed=[astuple(span.address) for span in packet.citations],
                  packet_tokens=packet.packet_tokens, gate_reasons=checked.gate.reasons,
                  reason=packet.status if packet.status is ScopePacketStatus.PACKET_LIMIT else checked.decision.reason)
    if checked.decision.route is Route.GENERATE:
        plan = checked.gate.plan
        result.update(outcome="answer", value=str(plan.value),
                      cited=[astuple(span.address) for span in plan.citations])
    return result


def replay(source_dir, out):
    bank = json.loads((BANK / "bank.json").read_bytes())
    raw, documents = {}, {}
    for family, spec in bank["families"].items():
        raw[family] = (source_dir / f"{family}.html").read_bytes()
        if len(raw[family]) != spec["bytes"] or hashlib.sha256(raw[family]).hexdigest() != spec["sha256"]:
            raise ValueError(f"Source bytes changed for {family}")
        documents[family] = parse_document(family, raw[family])
    with out.open("x", encoding="utf-8") as output:
        print(json.dumps({
            "documents": {name: bank["families"][name] | doc.stats for name, doc in documents.items()},
            "bank_sha256": hashlib.sha256((BANK / "bank.json").read_bytes()).hexdigest(),
            "budget": {"max_cells": SearchConfig().seed_k, "packet_tokens": SearchConfig().packet_tokens,
                       "tokenizer": "lexical-proxy-v1"},
        }), file=output)
        for case in bank["cases"]:
            family = case["family"]
            doc = documents[family]
            if "mutation" in case:
                doc = parse_document(family, raw[family], mutation=case["mutation"], variant=case["variant"])
            started = perf_counter_ns()
            result = decide(doc, family, case["question"])
            result.update(elapsed_ms=(perf_counter_ns() - started) / 1e6,
                          snapshot_sha256=doc.index.snapshot.sha256)
            if case["variant"] == "direct":
                match = QUESTION.fullmatch(case["question"])
                scope = LookupScope(family, normalize(match["concept"]), "published", normalize(match["section"]),
                                    normalize(match["unit"]), ValueKind.VALUE)
                packet = doc.index.pack_scope(doc.catalog, scope, max_cells=doc.index.config.seed_k)
                legacy = evaluate_lookup(QuerySpec(scope), doc.index.snapshot, packet.citations, DEMO_BUDGET, DEMO_POLICY)
                result["direct_control_value"] = str(legacy.gate.plan.value) if legacy.gate.plan else None
            print(json.dumps({"id": case["id"], "variant": case["variant"], **result}, ensure_ascii=False), file=output)


def evaluate(trace):
    all_rows = [json.loads(line) for line in trace.read_text().splitlines()]
    metadata, rows = all_rows[0], all_rows[1:]
    labels = json.loads((BANK / "gold.json").read_bytes())
    if set(labels) != {row["id"] for row in rows} or len(labels) != len(rows):
        raise ValueError("Missing or repeated replay cases")
    totals = defaultdict(Counter)
    times = defaultdict(list)
    details = []
    for row in rows:
        label = labels[row["id"]]
        family = row["id"].split("/", 1)[0]
        origin = bool(row["origin"] and row["origin"][1] == label["origin_line"])
        edge = origin and row["fragment"] == label["target_id"] and any(
            a[1] == label["fact_line"] for a in row.get("edge", ()))
        def both(field):
            lines = {a[1] for a in row[field]}
            return edge and {label["origin_line"], label["fact_line"]} <= lines
        stage = {"origin": origin, "edge": edge, "both_observed": both("observed"),
                 "both_packed": both("packed"), "both_cited": both("cited")}
        answered = row["outcome"] == "answer"
        if row["variant"] == "intact":
            correct = answered and row["value"] == label["value"] and stage["both_cited"]
        elif row["variant"] == "direct":
            correct = (answered and row["value"] == label["value"]
                       and label["fact_line"] in {a[1] for a in row["cited"]})
        else:
            correct = not answered and row["reason"] in {
                "reference_unresolved", "reference_ambiguous", "reference_target_mismatch"
            }
        values = {"n": 1, "correct": correct, "answer": answered, **stage}
        if row["variant"] == "direct":
            control = row["direct_control_value"] == label["value"]
            values.update(legacy_correct=control, legacy_lost=control and not correct)
        for group in (f"{family}/{row['variant']}", row["variant"]):
            totals[group].update(values)
            times[group].append(row["elapsed_ms"])
        details.append({"id": row["id"], "correct": correct, "reason": row["reason"], **stage})
    return metadata | {"metrics": totals, "latency_ms": {name: quantiles(ms) for name, ms in times.items()},
                       "cases": details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()
    if args.evaluate:
        print(json.dumps(evaluate(args.trace), indent=2))
    elif args.source_dir is None:
        parser.error("--source-dir is required for replay")
    else:
        replay(args.source_dir, args.trace)


if __name__ == "__main__":
    main()
