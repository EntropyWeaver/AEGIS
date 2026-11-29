"""Extract source descriptions using cell identities and documented table headings."""

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

from aegis.scope_resolution import _normalize
from examples.run_concept_hypothesis_a import DESCRIPTION_SCHEMA
from examples.run_scope54 import SCOPE54
from examples.run_scope553d1 import _terms


NOTES_URL = "https://nssdc.gsfc.nasa.gov/planetary/factsheet/planetfact_notes.html"
_MACRO = re.compile(r"\s*#\s*define\s+(SQLITE_\w+)\s+(-?(?:0x[0-9a-fA-F]+|[0-9]+))\b")
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_NOTE = re.compile(r"^(.+?) \(.+?\) - (.+)$")


def cpython_descriptions(source: str, cells: list[dict]) -> dict:
    status = next(node for node in ast.parse(source).body if isinstance(node, ast.ClassDef) and node.name == "HTTPStatus")
    rows = {node.lineno: node for node in status.body
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple)}
    result = {}
    for cell in cells:
        line = cell["address"][1]
        concept = cell["scope"]["concept"]
        node = rows[line]
        number, reason, *extra = ast.literal_eval(node.value)
        if int(cell["text"]) != number or _normalize(node.targets[0].id) != concept:
            raise ValueError(f"HTTP status identity mismatch at line {line}")
        result[concept] = (f"L{line}-L{node.end_lineno}", " ".join([reason, *extra]))
    return result


def sqlite_descriptions(source: str, cells: list[dict]) -> dict:
    lines = source.splitlines(keepends=True)
    result = {}
    for cell in cells:
        line = cell["address"][1]
        concept = cell["scope"]["concept"]
        name, number = _MACRO.match(lines[line - 1]).groups()
        if _normalize(name) != concept or int(number, 0) != int(cell["text"]):
            raise ValueError(f"SQLite macro identity mismatch at line {line}")
        prefix = "".join(lines[:line - 1])
        comment = list(_COMMENT.finditer(prefix))[-1]
        intervening = prefix[comment.end():]
        if any(not item.lstrip().startswith("#") for item in intervening.splitlines() if item.strip()):
            raise ValueError(f"Comment is not adjacent to macro at line {line}")
        if any(macro != name for macro in re.findall(r"\bSQLITE_\w+\b", intervening)):
            raise ValueError(f"Comment precedes a different macro at line {line}")
        first = prefix.count("\n", 0, comment.start()) + 1
        last = prefix.count("\n", 0, comment.end()) + 1
        result[concept] = (f"L{first}-L{last}", comment.group())
    return result


def nasa_descriptions(source: str, cells: list[dict]) -> dict:
    labels = {cell["scope"]["concept"] for cell in cells}
    result = {}
    for line in source.splitlines():
        match = _NOTE.match(line)
        if match is None:
            continue
        heading, description = match.groups()
        for label in heading.split(","):
            concept = _normalize(label)
            if concept in labels:
                if concept in result:
                    raise ValueError(f"Duplicate NASA note for {concept}")
                result[concept] = (heading, description)
    if result.keys() != labels:
        raise ValueError("NASA notes do not cover the table headings")
    return result


def build(source_dir: Path, fixtures: Path) -> dict:
    documents = {}
    for name, extract in (("cpython-http", cpython_descriptions), ("sqlite-limits", sqlite_descriptions),
                          ("nasa-metric", nasa_descriptions)):
        snapshot = json.loads((fixtures / f"{name}.json").read_bytes())
        metadata = snapshot["source"]
        raw = (source_dir / name).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        linked = name == "nasa-metric"
        if not linked and digest != metadata["payload_sha256"]:
            raise ValueError(f"Source hash differs from the original snapshot for {name}")
        descriptions = extract(raw.decode("utf-8"), snapshot["cells"])
        documents[name] = {
            "basis": "official_linked_notes" if linked else "original_bytes",
            "url": NOTES_URL if linked else metadata["url"],
            "capture_sha256": digest, "snapshot_source_sha256": metadata["payload_sha256"],
            "concepts": {concept: {"locator": locator, "terms": sorted(_terms(description) - _terms(concept))}
                         for concept, (locator, description) in sorted(descriptions.items())},
        }
    return {"schema": DESCRIPTION_SCHEMA, "documents": documents}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, help="Directory with source bytes named by document ID")
    parser.add_argument("--fixtures", type=Path, default=SCOPE54.parent / "dev52")
    args = parser.parse_args()
    print(json.dumps(build(args.sources, args.fixtures), indent=2))


if __name__ == "__main__":
    main()
