"""Freeze a state-first sample from three official data tables before retrieval."""

import argparse
import gzip
import hashlib
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

from lxml import html

SEED = 224057
STATES = set("""
Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|
Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|
Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|
New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|
South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|
Wisconsin|Wyoming
""".replace("\n", "").split("|"))


@dataclass(frozen=True)
class Column:
    raw_index: int
    concept: str
    phrase: str
    period: str
    unit: str
    kind: str = "value"


def census_columns(headers):
    if headers[0][1:4] != ["Total Area", "Land Area1", "Water Area1"] or headers[2][:2] != ["Sq. Mi.", "Sq. Km."]:
        raise ValueError("Unexpected Census header")
    metrics = (
        ("total area", "the size of the whole state", "total"),
        ("land area", "how much of the state is land", "value"),
        ("water area", "the part of the state covered by water", "value"),
        ("inland water area", "the amount of inland water", "value"),
        ("coastal water area", "the amount of coastal water", "value"),
        ("great lakes water area", "the area covered by the Great Lakes", "value"),
        ("territorial water area", "the area of territorial waters", "value"),
    )
    return [Column(1 + i * 2 + j, name, phrase, "2010", unit, kind)
            for i, (name, phrase, kind) in enumerate(metrics)
            for j, unit in enumerate(("square miles", "square kilometers"))]


def road_columns(headers):
    if headers[0] != ["STATE", "RURAL", "URBAN", "TOTAL"] or len(headers[1]) != 16:
        raise ValueError("Unexpected FHWA header")
    classes = ("interstate", "freeway and expressway", "principal arterial", "minor arterial",
               "major collector", "minor collector", "local road", "road")
    phrases = ("the Interstate network", "the freeways and expressways outside the Interstate system",
               "the other principal arterials", "the minor arterials", "the major collectors",
               "the minor collectors", "local streets", "all roads")
    return [Column(1 + i * 8 + j, f"{zone} {kind} mileage", f"{phrase} in {zone} areas", "2023", "miles")
            for i, zone in enumerate(("rural", "urban"))
            for j, (kind, phrase) in enumerate(zip(classes, phrases, strict=True))] + [
        Column(17, "total public road length", "the whole public road network", "2023", "miles", "total")
    ]


def eia_columns(headers):
    sectors = ("residential", "commercial", "industrial", "transportation", "all sectors")
    if tuple(item.lower() for item in headers[0][1:]) != sectors:
        raise ValueError("Unexpected EIA sectors")
    years = tuple(re.fullmatch(r"Year (\d{4})", item).group(1) for item in headers[1][1:])
    if years != ("2025", "2024") * 5:
        raise ValueError("Expected the frozen EIA vintage for Table 2.8")
    audience = ("households", "commercial customers", "industrial customers", "transport customers", "customers across all sectors")
    return [Column(j + 1, f"{sectors[j // 2]} electricity sales", f"electricity sold to {audience[j // 2]}",
                   year, "thousand megawatt hours") for j, year in enumerate(years)]


SOURCES = {
    "census": ("census-area", "census bureau", "https://www.census.gov/geographies/reference-files/2010/geo/state-area.html",
               3, 17, census_columns, "land area"),
    "fhwa": ("fhwa-road-length", "federal highway administration", "https://www.fhwa.dot.gov/policyinformation/statistics/2023/HM20.cfm",
             2, 18, road_columns, "rural road mileage"),
    "eia": ("eia-electricity-sales", "energy information administration", "https://www.eia.gov/electricity/annual/html/epa_02_08.html",
            2, 11, eia_columns, "residential electricity sales"),
}


def read_table(path):
    tree = html.fromstring(path.read_bytes())
    for table in tree.xpath("//table"):
        rows = [[" ".join(c.text_content().split()) for c in r.xpath("./th|./td")] for r in table.xpath(".//tr")]
        if any(row and row[0] == "California" for row in rows):
            return rows
    raise ValueError(f"No state data table in {path}")


def question(state, col, style, form):
    if style == "literal":
        return (
            f"What was the {col.concept} for {state} in {col.period}, in {col.unit}?",
            f"For {state}, give the {col.period} {col.concept} in {col.unit}.",
            f"In the {col.period} table, how many {col.unit} are listed for {state}'s {col.concept}?",
        )[form]
    if col.unit in ("miles", "square miles", "square kilometers"):
        return (
            f"For {state}, what figure does the {col.period} table give for {col.phrase}, in {col.unit}?",
            f"I need the {col.period} figure for {col.phrase} in {state}. Can you give it in {col.unit}?",
            f"How many {col.unit} does the {col.period} table report for {col.phrase} in {state}?",
        )[form]
    return (
        f"How much {col.phrase} in {state} in {col.period}? Give it in {col.unit}.",
        f"Can you give the {col.period} figure for {col.phrase} in {state}, in {col.unit}?",
        f"In {col.period}, what was the amount of {col.phrase} in {state} in {col.unit}?",
    )[form]


def prepare_family(key, sources_dir):
    family, entity, url, n_headers, width, mapping, stress_concept = SOURCES[key]
    source = sources_dir / f"{key}.html"
    rows = read_table(source)
    cols = mapping(rows[:n_headers])
    official_rows = [(i, row) for i, row in enumerate(rows, 1) if row and row[0] in STATES]
    if {r[0] for _, r in official_rows} != STATES or len(official_rows) != 50:
        raise ValueError(f"Expected 50 distinct state rows for {family}")
    cells, per_state = [], {}
    for line, row in official_rows:
        if len(row) != width:
            raise ValueError(f"Unexpected source row for {row[0]}")
        state = row[0]
        per_state[state] = []
        for col in cols:
            value = row[col.raw_index].replace(",", "")
            if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value):
                if value not in ("—", "–", "-", "", "NM", "NA"):
                    raise ValueError(f"Unmapped cell in {family}/{line}/{col.raw_index}: {value!r}")
                continue
            cell = {"address": [1, line, col.raw_index + 1], "text": value, "scope": {
                "entity": entity, "concept": col.concept, "period": col.period,
                "section": state.lower(), "unit": col.unit, "value_kind": col.kind,
            }}
            cells.append(cell)
            per_state[state].append((col, cell))
    rng = random.Random(f"{SEED}/{key}")
    states = rng.sample(sorted(per_state), 18)
    styles = ["literal"] * 9 + ["paraphrase"] * 9
    rng.shuffle(styles)
    cases, labels = [], {}
    for i, (state, style) in enumerate(zip(states, styles, strict=True), 1):
        col, cell = rng.choice(per_state[state])
        case = f"sample-{i:02}"
        cases.append({"id": case, "text": question(state, col, style, rng.randrange(3))})
        labels[case] = {"tag": style, "outcome": "answer", "scope": cell["scope"], "value": cell["text"],
                        "unit": col.unit, "tolerance": "0", "citations": [cell["address"]]}
    origin = {"url": url, "html_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "data": "Published table, modeled numeric cells in the 50 state rows; no blank cells imputed"}
    doc = {"family": family, "document_id": family, "source": origin, "cells": cells, "cases": cases}

    targets = [(col, cell) for _, row in official_rows for col, cell in per_state[row[0]]
               if col.concept == stress_concept and col == next(c for c in cols if c.concept == stress_concept)]
    col, anchor = targets[0]
    _, rival = next(item for item in targets[1:] if item[1]["text"] != anchor["text"])
    if rival["address"][1] - anchor["address"][1] > 2:
        raise ValueError("Stress values must appear in the same READ window")
    modified = [cell if cell is not rival else cell | {"scope": cell["scope"] | {"section": None}} for cell in cells]
    stress_id = f"{family}-partial"
    stress_doc = {"family": stress_id, "document_id": stress_id,
                  "source": origin | {"mutation": "Remove state label from rival cell", "cell": rival["address"]},
                  "cells": modified, "cases": [{"id": "partial", "text": question(anchor["scope"]["section"].title(), col, "literal", 0)}]}
    stress_gold = {"partial": {"tag": "partial-provenance-mutation", "outcome": "abstain", "scope": anchor["scope"]}}
    return doc, labels, stress_doc, stress_gold, {"source": origin, "rows": rows}


def dump_gzip(path, value):
    data = (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    path.write_bytes(gzip.compress(data, mtime=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    docs, controls, gold, stress_gold, official = [], [], {}, {}, {}
    for key in SOURCES:
        doc, labels, stress_doc, stress_labels, table = prepare_family(key, args.sources)
        docs.append(doc)
        controls.append(stress_doc)
        gold[doc["family"]] = labels
        stress_gold[stress_doc["family"]] = stress_labels
        official[key] = table
    for group, documents, labels in (("real", docs, gold), ("stress", controls, stress_gold)):
        dump_gzip(args.out / f"{group}.json.gz", {"schema": "aegis-read-bank-v1", "split": group, "documents": documents})
        (args.out / f"{group}-gold.json").write_text(json.dumps(labels, indent=2) + "\n")
    dump_gzip(args.out / "source-tables.json.gz", official)
    files = ("real.json.gz", "real-gold.json", "stress.json.gz", "stress-gold.json", "source-tables.json.gz")
    freeze = {"schema": "aegis-read-bank-freeze-v1", "base": "7f9f0f89b08e603f8e4dc5efab10c80f32f1621c",
              "seed": SEED, "sampling": "18 states per table, one eligible numeric cell per sampled state, styles shuffled before retrieval",
              "sha256": {name: hashlib.sha256((args.out / name).read_bytes()).hexdigest() for name in files},
              "families": {"real": [d["family"] for d in docs], "stress": [d["family"] for d in controls]}}
    (args.out / "freeze.json").write_text(json.dumps(freeze, indent=2) + "\n")


if __name__ == "__main__":
    main()
