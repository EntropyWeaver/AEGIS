import unittest
from dataclasses import replace

from aegis.evidence import CellAddress
from aegis.retrieval import RankedCell, SearchTrace, reciprocal_rank_fusion
from examples.evaluate_retrieval_audit import compare_packets, repaired
from examples.run_retrieval_audit import fusion_table, morphology
from examples.run_lookup import FIXTURES, load_snapshot
from aegis.scope_resolution import ScopeResolver


class RetrievalAuditTests(unittest.TestCase):
    def test_rrf_preserves_raw_scores_missing_branches_and_ties(self):
        a, b = (CellAddress(1, i, 1) for i in (1, 2))
        lex = (RankedCell(a, 2.4),)
        dense = (RankedCell(b, 0.81),)
        fused = reciprocal_rank_fusion(lex, dense)
        trace = SearchTrace(bm25=lex, bge=dense, fused=fused)
        rows = fusion_table(trace, 60)
        self.assertEqual([r["cell"] for r in rows], ["1/1/1", "1/2/1"])
        self.assertEqual(rows[0]["bm25"]["score"], 2.4)
        self.assertEqual(rows[1]["bge"]["score"], 0.81)
        self.assertEqual(rows[0]["bge"], {"rank": None, "score": None, "contribution": 0})
        self.assertAlmostEqual(rows[1]["rrf_score"], 1 / 61)
        broken = replace(trace, fused=(replace(fused[0], score=0.0), fused[1]))
        with self.assertRaises(ValueError):
            fusion_table(broken, 60)

    def test_presence_in_ranking_and_seed_does_not_imply_packet_hit(self):
        row = {"bm25_tokens": ["km"], "forced": {
            "ranking": [{"cell": "1/1/1", "rrf_rank": 1}], "entity_filter": None,
            "arms": {"hybrid": {"seeds": ["1/1/1"], "citations": []}}, "one_change_packets": {},
        }}
        manifest = {"cells": {"1/1/1": {"value": "12", "scope": {"entity": "nasa"}, "tokens": ["km"]}}}
        refs, hits = compare_packets(row, {"citations": [[1, 1, 1]]}, manifest)
        self.assertEqual(refs[0]["scores"]["rrf_rank"], 1)
        self.assertFalse(hits["hybrid"])
        _, controls = compare_packets(row, {}, manifest)
        self.assertIsNone(controls["hybrid"])

    def test_morphology_keeps_scope_fields_separate(self):
        snapshot = load_snapshot(FIXTURES / "dev52/nasa-metric.json")
        rows = list(morphology("nasa-metric", ScopeResolver(snapshot)))
        forms = {r["singular"]: r["observations"] for r in rows}
        self.assertEqual(forms["diameter"]["diameters"]["field_result"]["basis"], "missing")
        self.assertEqual(forms["hour"]["hour"]["field_result"]["value"], "hours")
        self.assertEqual(forms["hour"]["hours"]["field_result"]["value"], "hours")

    def test_unproposed_repair_keeps_original_outcome(self):
        before = {"outcome": "clarify", "reason": "ambiguous_query", "fact": None}
        self.assertEqual(repaired({"d2": {"fact": None, "reason": "ineligible_scope"}}, before), before)


if __name__ == "__main__":
    unittest.main()
