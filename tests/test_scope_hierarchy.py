import unittest
from dataclasses import replace
from importlib.util import find_spec

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, SourceCell, ValueKind

if find_spec("langgraph") is not None:
    from examples.evaluate_scope_hierarchy import _verify_shortlist
    from examples.run_scope_hierarchy import SectionIndex, _compatible


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ScopeHierarchyTests(unittest.TestCase):
    def setUp(self):
        self.scope = LookupScope("handbook", None, "2026", None, "days", ValueKind.VALUE)
        self.labels = ("registration", "screening", "appointment", "appeal", "archival")

    def test_section_pass_preserves_pair_scores_for_shortlisted_sections(self):
        scopes = {replace(self.scope, section=label, concept=f"{label} deadline") for label in self.labels}
        index = SectionIndex(scopes)
        terms = {"deadline", "registration", "screening", "appointment"}
        flat, tree = (index.rank(terms, hierarchical=enabled) for enabled in (False, True))
        self.assertEqual(flat["eligible_pairs"], 5)
        self.assertEqual(tree["eligible_pairs"], 3)
        self.assertEqual(set(tree["shortlisted_sections"]), terms - {"deadline"})
        _verify_shortlist({"flat": flat, "hierarchical": tree})

    def test_score_ties_at_the_section_cut_are_retained(self):
        scopes = {replace(self.scope, section=label, concept="deadline") for label in self.labels}
        index = SectionIndex(scopes)
        self.assertEqual(index.rank({"deadline"}, hierarchical=True)["eligible_pairs"], 5)
        self.assertEqual(index.rank({"unrelated"}, hierarchical=True)["ranking"], [])

    def test_group_retains_unit_period_entity_and_kind(self):
        original = replace(self.scope, section="registration", concept="deadline")
        other = replace(original, unit="weeks")
        incomplete = replace(original, section=None)
        cells = tuple(SourceCell(CellAddress(1, i, 1), "5", scope)
                      for i, scope in enumerate((original, other, incomplete), 1))
        groups = _compatible(DocumentSnapshot("handbook", cells))
        self.assertEqual(groups[self.scope], {original})
        self.assertEqual(groups[replace(self.scope, unit="weeks")], {other})
