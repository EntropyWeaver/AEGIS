"""Controls for the difference between a candidate and a verified section."""

import unittest
from dataclasses import replace

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, SourceCell, ValueKind
from aegis.scope_resolution import ScopeResolver
from examples.run_section_inference import infer_section


def cell(line, section, concept="rotor clearance", text="12"):
    scope = LookupScope("inspection", concept, "edition 4", section, "mm", ValueKind.VALUE)
    return SourceCell(CellAddress(1, line, 1), text, scope)


class SectionInferenceTests(unittest.TestCase):
    def trial(self, cells, *, complete, question="What is the rotor clearance in mm?",
              source_sections=None, packet_count=None):
        snapshot = DocumentSnapshot("test", tuple(cells))
        resolution = ScopeResolver(snapshot).resolve(question)
        packet = tuple(snapshot.cite(item.address) for item in cells[:packet_count])
        return infer_section(resolution, snapshot, packet, complete=complete,
                             source_sections=source_sections or {})

    def test_truncated_document_cannot_turn_one_visible_candidate_into_a_fact(self):
        north = cell(1, "north wing")
        south = cell(2, "south wing", text="17")
        landing = cell(3, "landing", concept="gate width")
        full = self.trial([north, south, landing], complete=True)
        self.assertEqual(full["reason"], "multiple_sections")
        truncated = self.trial([north, landing], complete=False)
        self.assertEqual(truncated["proposal"], "north wing")
        self.assertEqual(truncated["reason"], "uniqueness_unproven")
        self.assertIsNone(truncated["answer"])

    def test_requires_complete_evidence_and_keeps_numeric_conflict(self):
        cells = [cell(1, "north wing"), cell(2, "north wing", text="17"),
                 cell(3, "south wing", concept="gate width")]
        partial = self.trial(cells, complete=True, packet_count=1)
        self.assertEqual(partial["reason"], "incomplete_evidence_packet")
        conflict = self.trial(cells, complete=True)
        self.assertEqual(conflict["reason"], "verifier_rejected")
        self.assertIn("conflicting_evidence", conflict["gate"]["reasons"])
        self.assertIsNone(conflict["answer"])

    def test_pinned_structure_can_support_an_incomplete_snapshot(self):
        north = cell(1, "north wing")
        landing = cell(2, "landing", concept="gate width")
        trace = self.trial([north, landing], complete=False,
                           source_sections={"rotor clearance": "north wing"})
        self.assertEqual(trace["support"], "source_structure")
        self.assertEqual(trace["answer"]["fact"]["value"], "12")

    def test_source_disagreement_blocks_even_a_complete_catalog(self):
        north = cell(1, "north wing")
        landing = cell(2, "landing", concept="gate width")
        trace = self.trial([north, landing], complete=True,
                           source_sections={"rotor clearance": "south wing"})
        self.assertEqual(trace["reason"], "section_conflicts_with_source")
        self.assertIsNone(trace["answer"])

    def test_explicit_unknown_section_vetoes_candidate(self):
        north = cell(1, "north wing")
        landing = cell(2, "landing", concept="gate width")
        trace = self.trial([north, landing], complete=True,
                           question="What is the rotor clearance in mm in the east wing?")
        self.assertEqual(trace["reason"], "section_resolver_veto")
        self.assertIsNone(trace["proposal"])

    def test_missing_section_metadata_cannot_hide_a_conflict(self):
        north = cell(1, "north wing")
        unknown = cell(2, None, text="17")
        landing = cell(3, "landing", concept="gate width")
        trace = self.trial([north, unknown, landing], complete=True)
        self.assertEqual(trace["reason"], "verifier_rejected")
        self.assertIn("structure_unknown", trace["gate"]["reasons"])
        self.assertIsNone(trace["answer"])

    def test_invalid_citation_is_rejected_by_the_original_gate(self):
        north = cell(1, "north wing")
        landing = cell(2, "landing", concept="gate width")
        snapshot = DocumentSnapshot("test", (north, landing))
        resolution = ScopeResolver(snapshot).resolve("What is the rotor clearance in mm?")
        forged = replace(snapshot.cite(north.address), text="17")
        trace = infer_section(resolution, snapshot, (forged,), complete=True, source_sections={})
        self.assertEqual(trace["reason"], "verifier_rejected")
        self.assertIn("invalid_provenance", trace["gate"]["reasons"])


if __name__ == "__main__":
    unittest.main()
