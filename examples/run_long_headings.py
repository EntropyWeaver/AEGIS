"""Replay flat and heading-first rankers on the same long RFCs."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import LookupScope, ValueKind
from aegis.retrieval import Encoder
from examples.run_scope553d1 import _terms
from examples.run_scope_hierarchy import SECTION_CUT, SectionIndex


SCHEMA = "aegis-long-rfc-heading-rank-v1"
ARM_NAMES = ("flat_bm25", "heading_bm25", "flat_bge", "heading_bge")
FIXTURE = Path(__file__).parent / "fixtures" / "long_headings"
HEADING = re.compile(r"([1-9]\d*(?:\.\d+)*)\. {1,4}(\S.*)")


def extract_headings(text: str) -> dict[str, str]:
    headings: dict[str, str] = {}
    for line in text.splitlines():
        match = HEADING.fullmatch(line)
        if match:
            number, title = match.groups()
            if number in headings:
                raise ValueError(f"Duplicate section {number}")
            headings[number] = title.strip()
    if not headings or any("." in number and number.rsplit(".", 1)[0] not in headings for number in headings):
        raise ValueError("Expected a complete hierarchy of numbered headings")
    return headings


def _pairs(headings: dict[str, str], document: str, title: str) -> set[LookupScope]:
    parents = {"": title} | headings
    return {
        LookupScope(document, f"{number} {caption}", "rfc", f"{parent} {parents[parent]}".strip(), "heading", ValueKind.VALUE)
        for number, caption in headings.items()
        for parent in (number.rpartition(".")[0],)
    }


def _compact(ranked: dict) -> dict:
    return {
        "pairs": ranked["eligible_pairs"],
        "ranking": [{"id": item["concept"].split(" ", 1)[0], "score": item["score"]}
                    for item in ranked["ranking"]],
        **({"top2_gap": ranked["top2_gap"]} if "top2_gap" in ranked else {}),
    }


def replay(source_dir: Path, raw_questions: bytes, encoder: Encoder):
    yield {
        "type": "collection", "schema": SCHEMA, "encoder": encoder.tokenizer_id, "section_cut": SECTION_CUT,
        "questions_sha256": hashlib.sha256(raw_questions).hexdigest(), "api_calls": 0,
    }
    for document in json.loads(raw_questions)["documents"]:
        name = document["id"]
        raw = (source_dir / f"{name}.txt").read_bytes()
        if hashlib.sha256(raw).hexdigest() != document["sha256"]:
            raise ValueError(f"RFC bytes differ from the frozen source for {name}")
        headings = extract_headings(raw.decode("utf-8"))
        started = perf_counter_ns()
        index = SectionIndex(_pairs(headings, name, document["title"]))
        lexical_ms = (perf_counter_ns() - started) / 1_000_000
        started = perf_counter_ns()
        dense = index.build_dense(encoder)
        dense_ms = (perf_counter_ns() - started) / 1_000_000
        yield {
            "type": "document", "id": name, "sha256": document["sha256"], "headings": headings,
            "bytes": len(raw), "words": len(raw.split()), "lexical_index_ms": lexical_ms, "dense_index_ms": dense_ms,
        }
        for position, (case, question) in enumerate(document["questions"].items()):
            terms = _terms(question)
            lexical_query = " ".join(sorted(terms))
            arms = {}
            for arm in ARM_NAMES[position % 4:] + ARM_NAMES[:position % 4]:
                started = perf_counter_ns()
                shortlist = None
                if arm.endswith("bm25"):
                    ranked = index.rank(terms, hierarchical=arm == "heading_bm25")
                    if arm == "heading_bm25":
                        shortlist = ranked["shortlisted_sections"]
                else:
                    if arm == "heading_bge":
                        _, shortlist = index.shortlist(lexical_query)
                    ranked = index.rank_dense(question, terms, dense, shortlist=shortlist)
                elapsed = (perf_counter_ns() - started) / 1_000_000
                arms[arm] = _compact(ranked) | {"elapsed_ms": elapsed, "shortlist": sorted(shortlist) if shortlist is not None else None}
            yield {"type": "query", "document": name, "id": case, "question": question, "arms": arms}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("--questions", type=Path, default=FIXTURE / "questions.json")
    parser.add_argument("--offline-encoder", action="store_true")
    args = parser.parse_args()
    encoder = BGEEncoder(local_files_only=args.offline_encoder)
    encoder.encode_query("Which section covers a document heading?")
    for row in replay(args.source_dir, args.questions.read_bytes(), encoder):
        print(json.dumps(row))


if __name__ == "__main__":
    main()
