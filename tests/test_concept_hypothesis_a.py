import unittest
from dataclasses import replace
from importlib.util import find_spec

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, SourceCell, ValueKind

if find_spec("langgraph") is not None:
    from examples.run_concept_hypothesis_a import ConceptRanker, conservative_rank, strong_lead


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ConceptRankingTests(unittest.TestCase):
    def setUp(self):
        self.scope = LookupScope("lab", None, "2026", "balance", "kg", ValueKind.VALUE)
        self.packet = {"alpha particle mass"}
        self.ranker = ConceptRanker(DocumentSnapshot("sample", (
            self.cell(1, "alpha particle mass"),
            self.cell(2, "beta particle mass"),
            self.cell(3, "gamma particle mass", unit="g"),
            self.cell(4, "gamma particle mass", period="2027"),
            self.cell(5, "gamma particle mass", section="archived balance"),
        )))

    def cell(self, row, label, **changes):
        return SourceCell(CellAddress(1, row, 1), "4", replace(self.scope, concept=label, **changes))

    def test_catalog_adds_candidate_beyond_packet_without_changing_shared_score(self):
        question = "What is the beta particle mass in kg?"
        packet = self.ranker.rank(question, self.scope, self.packet, catalog=False)
        catalog = self.ranker.rank(question, self.scope, self.packet, catalog=True)
        self.assertEqual([item.concept for item in packet], ["alpha particle mass"])
        self.assertEqual([item.concept for item in catalog], ["beta particle mass", "alpha particle mass"])
        self.assertFalse(catalog[0].in_packet)
        self.assertEqual(catalog[1], packet[0])

    def test_same_known_fields_required_for_catalog_candidates(self):
        question = "What is the gamma particle mass in kg?"
        catalog = self.ranker.rank(question, self.scope, self.packet, catalog=True)
        self.assertNotIn("gamma particle mass", {item.concept for item in catalog})
        self.assertEqual(self.ranker.rank(question, replace(self.scope, section=None), self.packet, catalog=True), ())
        self.assertEqual(self.ranker.rank("What is in the lab balance?", self.scope, self.packet, catalog=True), ())

    def test_catalog_competitor_prevents_false_strong_lead(self):
        question = "What is the particle mass in kg?"
        packet = self.ranker.rank(question, self.scope, self.packet, catalog=False)
        catalog = self.ranker.rank(question, self.scope, self.packet, catalog=True)
        self.assertTrue(strong_lead(packet))
        self.assertFalse(strong_lead(catalog))
        ranks = {item.concept: item.score for item in catalog}
        self.assertEqual(conservative_rank(ranks, "alpha particle mass"), 2)
        self.assertEqual(conservative_rank(ranks, "beta particle mass"), 2)
        self.assertIsNone(conservative_rank(ranks, "gamma particle mass"))

    def test_descriptions_add_vocabulary_with_the_same_scope_and_catalog(self):
        snapshot = DocumentSnapshot("sample", (
            self.cell(1, "orbital period"),
            self.cell(2, "rotation period"),
            self.cell(3, "length of day", unit="hours"),
        ))
        question = "What is the time between successive meridian crossings?"
        baseline = ConceptRanker(snapshot)
        tested = ConceptRanker(snapshot, {
            "orbital period": ("year", "trajectory"),
            "rotation period": ("meridian", "crossings"),
            "length of day": ("meridian", "crossings"),
        })
        self.assertEqual(baseline.addresses, tested.addresses)
        self.assertEqual(baseline.compatible, tested.compatible)
        self.assertEqual(baseline.rank(question, self.scope, set(), catalog=True), ())
        ranking = tested.rank(question, self.scope, set(), catalog=True)
        self.assertEqual([candidate.concept for candidate in ranking], ["rotation period"])
        self.assertEqual(ranking[0].shared_terms, ("crossings", "meridian"))
        with self.assertRaises(ValueError):
            ConceptRanker(snapshot, {"absent concept": ("new",)})
