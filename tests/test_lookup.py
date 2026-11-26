import unittest
from dataclasses import replace
from decimal import Decimal

from aegis.evidence import (
    CellAddress,
    DocumentSnapshot,
    EvidenceReason,
    GateStatus,
    LookupScope,
    QuerySpec,
    SourceCell,
    ValueKind,
    verify_lookup,
)
from aegis.lookup import evaluate_lookup
from aegis.routing import LookupStage, Resources, Route, RouteReason, RoutingPolicy


SCOPE = LookupScope("region", "income", "2024-25", "statement-3", "crore", ValueKind.TOTAL)
QUERY = QuerySpec(SCOPE)
POLICY = RoutingPolicy(
    read_and_reverify=Resources(20, 50, 2000),
    generate_and_validate=Resources(10, 15, 1000),
)
BUDGET = Resources(30, 65, 3000)
FIRST = SourceCell(CellAddress(1, 2, 3), "9.10", SCOPE)


class LookupTests(unittest.TestCase):
    def test_unretrieved_cell_does_not_leak_into_plan(self):
        snapshot = DocumentSnapshot("report", (FIRST,))
        result = evaluate_lookup(QUERY, snapshot, [], BUDGET, POLICY)
        self.assertEqual(result.gate.reasons, (EvidenceReason.INSUFFICIENT_EVIDENCE,))
        self.assertIsNone(result.gate.plan)
        self.assertEqual(result.decision.route, Route.READ)

    def test_stale_or_mismatched_citation_vetoes_an_otherwise_valid_packet(self):
        snapshot = DocumentSnapshot("report", (FIRST,))
        valid = snapshot.cite(FIRST.address)
        old_snapshot = DocumentSnapshot(
            "report", (replace(FIRST, scope=replace(SCOPE, unit="lakh")),),
        )
        for invalid in (
            old_snapshot.cite(FIRST.address),
            replace(valid, document_id="another-report"),
            replace(valid, address=CellAddress(1, 2, 4)),
            replace(valid, text="9.11"),
        ):
            with self.subTest(invalid=invalid):
                result = evaluate_lookup(QUERY, snapshot, [valid, invalid], BUDGET, POLICY)
                self.assertEqual(result.gate.status, GateStatus.FAIL)
                self.assertEqual(result.decision.reason, RouteReason.INVALID_PROVENANCE)
                self.assertIsNone(result.gate.plan)

    def test_same_fact_with_different_values_blocks_generation(self):
        second = SourceCell(CellAddress(1, 4, 3), "9.11", SCOPE)
        snapshot = DocumentSnapshot("report", (FIRST, second))
        result = evaluate_lookup(
            QUERY, snapshot, [snapshot.cite(c.address) for c in (FIRST, second)], BUDGET, POLICY,
        )
        self.assertEqual(result.gate.reasons, (EvidenceReason.CONFLICTING_EVIDENCE,))
        self.assertEqual(result.decision.route, Route.ABSTAIN)

    def test_exact_duplicates_and_equivalent_decimals_are_not_conflicts(self):
        second = SourceCell(CellAddress(1, 4, 3), "9.100", SCOPE)
        snapshot = DocumentSnapshot("report", (second, FIRST))
        first_cite, second_cite = snapshot.cite(FIRST.address), snapshot.cite(second.address)
        gate = verify_lookup(QUERY, snapshot, [second_cite, first_cite, first_cite])
        self.assertEqual(gate.status, GateStatus.PASS)
        self.assertIsNotNone(gate.plan)
        self.assertEqual(gate.plan.value, Decimal("9.10"))
        self.assertEqual(gate.plan.citations, (first_cite, second_cite))
        self.assertEqual(snapshot.sha256, DocumentSnapshot("report", (FIRST, second)).sha256)

    def test_possible_conflict_with_unresolved_structure_blocks_generation(self):
        second = SourceCell(CellAddress(1, 4, 3), "9.11", replace(SCOPE, section=None))
        snapshot = DocumentSnapshot("report", (FIRST, second))
        gate = verify_lookup(QUERY, snapshot, [snapshot.cite(c.address) for c in (FIRST, second)])
        self.assertEqual(gate.status, GateStatus.UNKNOWN)
        self.assertEqual(gate.reasons, (EvidenceReason.STRUCTURE_UNKNOWN,))
        self.assertIsNone(gate.plan)

    def test_recognized_rows_with_a_different_unit_are_ineligible(self):
        wrong_unit = replace(FIRST, scope=replace(SCOPE, unit="lakh"))
        snapshot = DocumentSnapshot("report", (wrong_unit,))
        gate = verify_lookup(QUERY, snapshot, [snapshot.cite(FIRST.address)])
        self.assertEqual(gate.status, GateStatus.FAIL)
        self.assertEqual(gate.reasons, (EvidenceReason.WRONG_UNIT,))
        self.assertIsNone(gate.plan)

    def test_unrecognized_number_format_is_not_coerced(self):
        snapshot = DocumentSnapshot("report", (replace(FIRST, text="1.234,56"),))
        result = evaluate_lookup(
            QUERY, snapshot, [snapshot.cite(FIRST.address)], BUDGET, POLICY,
        )
        self.assertEqual(result.gate.status, GateStatus.UNKNOWN)
        self.assertEqual(result.gate.reasons, (EvidenceReason.UNSUPPORTED_NUMBER_FORMAT,))
        self.assertEqual(result.decision.route, Route.ABSTAIN)

    def test_budget_must_cover_read_and_final_in_every_dimension(self):
        snapshot = DocumentSnapshot("report", (FIRST,))
        for field in ("milliseconds", "tokens", "usd_micros"):
            budget = replace(BUDGET, **{field: getattr(BUDGET, field) - 1})
            with self.subTest(field=field):
                result = evaluate_lookup(QUERY, snapshot, [], budget, POLICY)
                self.assertEqual(result.decision.reason, RouteReason.READ_BUDGET_UNAVAILABLE)

    def test_second_gate_keeps_existing_evidence_and_cannot_restart_read(self):
        wrong = replace(FIRST, scope=replace(SCOPE, value_kind=ValueKind.SUBTOTAL))
        correct = replace(FIRST, address=CellAddress(1, 3, 3))
        snapshot = DocumentSnapshot("report", (wrong, correct))
        initial = [snapshot.cite(wrong.address)]
        self.assertEqual(evaluate_lookup(QUERY, snapshot, initial, BUDGET, POLICY).decision.route, Route.READ)
        still_wrong = evaluate_lookup(
            QUERY, snapshot, initial, BUDGET, POLICY, stage=LookupStage.AFTER_READ,
        )
        repaired = evaluate_lookup(
            QUERY, snapshot, [*initial, snapshot.cite(correct.address)],
            POLICY.generate_and_validate, POLICY, stage=LookupStage.AFTER_READ,
        )
        self.assertEqual(still_wrong.decision.reason, RouteReason.READ_EXHAUSTED)
        self.assertEqual(repaired.decision.route, Route.GENERATE)


if __name__ == "__main__":
    unittest.main()
