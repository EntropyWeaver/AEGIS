"""Write one JSON line per case without loading reference answers."""

import json
from dataclasses import astuple, replace
from pathlib import Path

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, QuerySpec, ReferenceEdge, SourceCell, ValueKind
from aegis.lookup import LookupResult, evaluate_lookup
from aegis.routing import LookupStage, Resources, Route, RoutingPolicy


FIXTURES = Path(__file__).with_name("fixtures")
DEMO_POLICY = RoutingPolicy(
    read_and_reverify=Resources(5000, 2000, 2000),
    generate_and_validate=Resources(2000, 1000, 1000),
)
DEMO_BUDGET = Resources(7000, 3000, 3000)


def parse_scope(data: dict) -> LookupScope:
    kind = data["value_kind"]
    return LookupScope(**(data | {"value_kind": ValueKind(kind) if kind is not None else None}))


def describe_step(result: LookupResult) -> dict:
    return {
        "route": result.decision.route,
        "reason": result.decision.reason,
        "gate": result.gate.status,
        "evidence_reasons": result.gate.reasons,
        **({"missing_fields": result.decision.missing_fields}
           if result.decision.missing_fields else {}),
    }


def load_snapshot(path: Path) -> DocumentSnapshot:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return DocumentSnapshot(
        doc["document_id"],
        tuple(
            SourceCell(CellAddress(*cell["address"]), cell["text"], parse_scope(cell["scope"]))
            for cell in doc["cells"]
        ),
        tuple(
            ReferenceEdge(CellAddress(*edge["source"]), CellAddress(*edge["target"]))
            for edge in doc.get("references", ())
        ),
    )


def run_cases() -> None:
    snapshot = load_snapshot(FIXTURES / "report.json")
    queries = json.loads((FIXTURES / "queries.json").read_text(encoding="utf-8"))
    for case in queries["cases"]:
        spec = QuerySpec(parse_scope(queries["query_defaults"] | case.get("query", {})))
        spans = [snapshot.cite(CellAddress(*address)) for address in case["initial"]]
        if "replace_first_citation_text" in case:
            spans[0] = replace(spans[0], text=case["replace_first_citation_text"])
        budget = Resources(*case["budget"]) if "budget" in case else DEMO_BUDGET
        result = evaluate_lookup(spec, snapshot, spans, budget, DEMO_POLICY)
        steps = [describe_step(result)]

        if result.decision.route is Route.READ and "after_read" in case:
            spans.extend(snapshot.cite(CellAddress(*address)) for address in case["after_read"])
            # These fixtures use a known remaining budget after the simulated read.
            result = evaluate_lookup(
                spec, snapshot, spans, DEMO_POLICY.generate_and_validate, DEMO_POLICY,
                stage=LookupStage.AFTER_READ,
            )
            steps.append(describe_step(result))

        plan = result.gate.plan if result.decision.route is Route.GENERATE else None
        fact = None if plan is None else {
            "value": str(plan.value),
            "unit": plan.scope.unit,
            "addresses": [astuple(citation.address) for citation in plan.citations],
        }
        print(json.dumps({
            "id": case["id"],
            "document_id": snapshot.document_id,
            "snapshot_sha256": snapshot.sha256,
            "policy_version": result.decision.policy_version,
            "steps": steps,
            "fact": fact,
        }))


if __name__ == "__main__":
    run_cases()
