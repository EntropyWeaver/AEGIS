import unittest
from dataclasses import replace
from importlib.util import find_spec

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, QuerySpec, SourceCell, ValueKind
from aegis.scope_resolution import FieldResolution, ResolutionBasis, ScopeResolution

if find_spec("langgraph") is not None:
    from examples.run_scope553d1 import repair_concept


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ConceptRepairTests(unittest.TestCase):
    def setUp(self):
        self.scope = LookupScope("catalogue", None, "2026", "standard", "kg", ValueKind.VALUE)
        self.question = "What mass does the catalogue give for a proton in kg?"

    def run_repair(self, cells, *, question=None, scope=None, basis=ResolutionBasis.MISSING, packet=None):
        snapshot = DocumentSnapshot("sample", tuple(cells))
        resolution = ScopeResolution(QuerySpec(scope or self.scope), (FieldResolution("concept", basis),))
        spans = tuple(snapshot.cite(cell.address) for cell in cells) if packet is None else packet
        return repair_concept(question or self.question, resolution, snapshot, spans)

    def cell(self, row, concept, value, *, scope=None):
        return SourceCell(CellAddress(1, row, 1), value, replace(scope or self.scope, concept=concept))

    def test_unique_two_term_concept_is_verified_without_modifying_other_fields(self):
        result = self.run_repair([self.cell(1, "proton mass", "2"), self.cell(2, "neutron mass", "3")])
        self.assertEqual(result.reason, "verified")
        self.assertEqual(result.proposal, "proton mass")
        self.assertEqual(result.gate.plan.scope, replace(self.scope, concept="proton mass"))
        self.assertEqual(str(result.gate.plan.value), "2")

    def test_known_fields_must_match_exactly(self):
        different = replace(self.scope, unit="g")
        result = self.run_repair([self.cell(1, "proton mass", "2", scope=different)])
        self.assertEqual(result.reason, "no_compatible_cell")
        result = self.run_repair([self.cell(1, "proton mass", "2")], scope=replace(self.scope, period=None))
        self.assertEqual(result.reason, "ineligible_scope")

    def test_one_term_or_competing_concepts_keep_clarification(self):
        result = self.run_repair([self.cell(1, "neutron mass", "3")])
        self.assertEqual(result.reason, "insufficient_question_support")
        result = self.run_repair([self.cell(1, "proton mass", "2"), self.cell(2, "proton mass reference", "3")])
        self.assertEqual(result.reason, "competing_concepts")
        self.assertIsNone(result.gate)

    def test_unit_scale_and_literal_resolver_vetoes_are_preserved(self):
        scope = replace(self.scope, unit="km")
        packet = [self.cell(1, "closest approach", "2", scope=scope)]
        result = self.run_repair(packet, question="Give closest approach in million km.", scope=scope)
        self.assertEqual(result.reason, "scaled_unit_unresolved")
        result = self.run_repair([self.cell(1, "proton mass", "2")], basis=ResolutionBasis.UNRECOGNIZED)
        self.assertEqual(result.reason, "resolver_veto")

    def test_verifier_sees_entire_packet_and_vetoes_conflicting_amounts(self):
        result = self.run_repair([self.cell(1, "proton mass", "2"), self.cell(2, "proton mass", "3")])
        self.assertEqual(result.reason, "verifier_rejected")
        self.assertEqual(result.gate.reasons, ("conflicting_evidence",))
        self.assertEqual(result.proposal, "proton mass")
        self.assertIsNone(result.gate.plan)
