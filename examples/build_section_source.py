"""Verify the pinned HTTPStatus source and record its structural section mapping."""

import argparse
import ast
import hashlib
import json
from pathlib import Path

from aegis.scope_resolution import _normalize
from examples.run_lookup import FIXTURES, load_snapshot


SNAPSHOT = FIXTURES / "dev52/cpython-http.json"
SECTION_SOURCE = FIXTURES / "section_inference/cpython-http.json"
SCHEMA = "aegis-httpstatus-section-source-v1"


def build(raw: bytes, snapshot_path: Path = SNAPSHOT) -> dict:
    fixture = json.loads(snapshot_path.read_bytes())
    source = fixture["source"]
    if hashlib.sha256(raw).hexdigest() != source["payload_sha256"]:
        raise ValueError("HTTPStatus source does not match the snapshot provenance")
    enum, = (node for node in ast.parse(raw).body
             if isinstance(node, ast.ClassDef) and node.name == "HTTPStatus")
    declarations = {}
    for node in enum.body:
        if not isinstance(node, ast.Assign):
            continue
        target, = node.targets
        if not isinstance(target, ast.Name) or not target.id.isupper():
            raise ValueError("Unexpected HTTPStatus declaration")
        code, *_ = ast.literal_eval(node.value)
        concept = _normalize(target.id)
        if concept in declarations or type(code) is not int or not 100 <= code < 600:
            raise ValueError("Invalid or duplicate HTTPStatus declaration")
        declarations[concept] = (node.lineno, str(code), f"{code // 100}xx")

    snapshot = load_snapshot(snapshot_path)
    for cell in snapshot.cells:
        line, value, section = declarations[cell.scope.concept]
        if ((cell.address.page, cell.address.line, cell.address.column) != (1, line, 1)
                or (cell.text, cell.scope.section) != (value, section)
                or (cell.scope.entity, cell.scope.period, cell.scope.unit, cell.scope.value_kind)
                != ("cpython httpstatus", source["edition"], "http status code", "value")):
            raise ValueError("Snapshot cell disagrees with the pinned HTTPStatus source")

    return {
        "schema": SCHEMA,
        "snapshot_sha256": snapshot.sha256,
        "payload_sha256": source["payload_sha256"],
        "sections": {concept: declaration[2] for concept, declaration in sorted(declarations.items())},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source.read_bytes()), indent=2))


if __name__ == "__main__":
    main()
