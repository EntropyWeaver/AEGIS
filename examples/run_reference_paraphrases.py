"""Measure a conservative paraphrase adapter and exact target binding."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter_ns

from examples.run_full_references import FIXTURES, decide, normalize, parse_document

BANK = FIXTURES / "reference_paraphrases"
ORIGIN = re.compile(
    r"(?:From the section on |In )(?P<section>[^,]+), "
    r"(?:use the (?P<use>.+?) link|follow the link about (?P<follow>.+?))\. (?P<request>.+)",
    re.I,
)
TARGET = re.compile(
    r"(?:the definition of a (?P<definition>.+?) under (?P<under>[^,?]+)|"
    r"the (?P<named>[\w -]+?) definition in (?P<in>[^,?]+)|"
    r"the (?P<section>[\w -]+?) section as a whole)",
    re.I,
)
HEADING_ALIASES = {
    "setext titles": "setext headings",
    "escapes with a backslash": "backslash escapes",
    "block quotations": "block quotes",
    "dumping": "dump",
    "styles of nodes": "node styles",
    "prefixes on lines": "line prefixes",
    "literal scalars": "literal style",
}
LINK_ALIASES = {
    "code fences": "code fence",
    "fenced blocks": "fenced code blocks",
    "quotation markers": "block quote markers",
    "blockquote markers": "block quote markers",
    "atx title": "atx heading",
    "atx headings": "atx heading",
    "node types": "node kinds",
    "types of nodes": "node kinds",
    "block scalars": "block scalar",
    "block-style scalars": "block scalar",
    "flow scalar forms": "flow scalar styles",
    "styles of flow scalars": "flow scalar styles",
    "chomping": "chomped",
    "chomped line breaks": "chomped",
}
QUANTITIES = {
    ("minimum", "backtick characters"): r"\b(?:backticks|grave accents)\b",
    ("maximum", "spaces"): r"\b(?:indentation in spaces|indentation spaces)\b",
    ("maximum", "hash characters"): r"\b(?:hash marks|number signs)\b",
    ("count", "kinds"): r"\b(?:kinds|varieties) of nodes\b",
    ("count", "block scalar styles"): r"\b(?:styles of block scalar|block scalar forms)\b",
    ("count", "flow scalar styles"): r"\b(?:styles of flow scalar|flow scalar forms)\b",
    ("count", "chomping methods"): r"\b(?:chomping options|ways of chomping)\b",
}
METRIC = {
    "minimum": r"\b(?:least number|at minimum)\b",
    "maximum": r"\b(?:greatest|at most)\b",
    "count": r"\bhow many\b",
}


def alias(text, mapping):
    value = normalize(text)
    return mapping.get(value, value)


def interpret(question):
    origin = ORIGIN.fullmatch(question)
    if origin is None:
        return None
    request = origin["request"].casefold()
    target = TARGET.search(request)
    if target is None:
        return None
    if target["section"]:
        section = normalize(target["section"])
        expected = ("section", section)
    else:
        section = normalize(target["under"] or target["in"])
        name = normalize(target["definition"] or target["named"]).replace("-", " ")
        expected = ("definition", name)
    # Strip the destination phrase before looking for semantic quantity cues.
    query = request[:target.start()] + request[target.end():]
    quantities = [(kind, unit) for (kind, unit), pattern in QUANTITIES.items()
                  if re.search(pattern, query) and re.search(METRIC[kind], query)]
    if len(quantities) != 1:
        return None
    kind, unit = quantities[0]
    heading = alias(origin["section"], HEADING_ALIASES)
    label = alias(origin["use"] or origin["follow"], LINK_ALIASES)
    canonical = (f'In “{heading}”, follow the reference labeled “{label}”. '
                 f'What is the {kind} of {unit} in “{section}”?')
    return canonical, expected


def replay(source_dir, out):
    manifest = json.loads((BANK / "bank.json").read_bytes())
    raw, documents = {}, {}
    for family, spec in manifest["families"].items():
        raw[family] = (source_dir / f"{family}.html").read_bytes()
        if hashlib.sha256(raw[family]).hexdigest() != spec["sha256"]:
            raise ValueError(f"Unexpected bytes for {family}")
        documents[family] = parse_document(family, raw[family])
    with out.open("x", encoding="utf-8") as output:
        for case in manifest["cases"]:
            family, question = case["family"], case["question"]
            doc = documents[family]
            mutation = case.get("mutation")
            if mutation:
                doc = parse_document(family, raw[family], mutation=mutation, variant="redirected")
            original = decide(doc, family, case.get("legacy_question", question))
            started = perf_counter_ns()
            interpreted = interpret(question)
            if interpreted:
                canonical, expected = interpreted
                candidate = decide(doc, family, canonical, expected_target=expected)
                scope_only = decide(doc, family, canonical)
            else:
                candidate = decide(doc, family, question)
                scope_only = candidate
            row = {"id": case["id"], "cohort": case["cohort"], "snapshot_sha256": doc.index.snapshot.sha256,
                   "interpretation": interpreted, "legacy": original, "scope_only": scope_only, "candidate": candidate,
                   "candidate_ms": (perf_counter_ns() - started) / 1e6}
            if mutation:
                original_fragment = mutation["href"][1:]
                alternate = mutation["decoy_href"][1:]
                home = doc.fragment_sections.get(original_fragment)
                row["same_section"] = bool(home and home == doc.fragment_sections.get(alternate))
                if not row["same_section"] or not original["edge"]:
                    raise ValueError(f"Control must redirect to a linked fact in the same section: {case['id']}")
            print(json.dumps(row, ensure_ascii=False), file=output)


def evaluate(trace):
    gold = json.loads((BANK / "gold.json").read_bytes())
    records = [json.loads(line) for line in trace.read_text().splitlines()]
    if {r["id"] for r in records} != set(gold) or len(records) != len(gold):
        raise ValueError("Replay doesn't match frozen case IDs")
    totals = defaultdict(Counter)
    details = []
    for row in records:
        label = gold[row["id"]]
        entry = {"id": row["id"], "arms": {}}
        for arm in ("legacy", "scope_only", "candidate"):
            result = row[arm]
            origin = bool(result["origin"] and result["origin"][1] == label["origin_line"])
            edge = origin and result["fragment"] == label["target_id"] and any(
                location[1] == label["fact_line"] for location in result["edge"])
            stage = {"origin": origin, "edge": edge}
            for field in ("observed", "packed", "cited"):
                lines = {address[1] for address in result[field]}
                stage["both_" + field] = bool(edge and {label["origin_line"], label["fact_line"]} <= lines)
            answer = result["outcome"] == "answer"
            if row["cohort"] == "same-section":
                correct = not answer and result["reason"] == "reference_anchor_mismatch"
            elif row["cohort"] == "direct":
                correct = answer and result["value"] == label["value"] and any(
                    a[1] == label["fact_line"] for a in result["cited"])
            else:
                correct = answer and result["value"] == label["value"] and stage["both_cited"]
            totals[row["cohort"], arm].update(n=1, correct=correct, answers=answer, **stage)
            entry["arms"][arm] = {"correct": correct, "reason": result["reason"], **stage}
        details.append(entry)
    return {"metrics": {"/".join(key): value for key, value in totals.items()}, "cases": details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()
    if args.evaluate:
        print(json.dumps(evaluate(args.trace), indent=2))
    elif args.sources:
        replay(args.sources, args.trace)
    else:
        parser.error("--sources is required to replay")


if __name__ == "__main__":
    main()
