import os
import unittest
from dataclasses import replace
from decimal import Decimal

from aegis.evidence import (
    CellAddress, DocumentSnapshot, EvidenceReason, LookupScope, QuerySpec, SourceCell, ValueKind,
)
from aegis.retrieval import RankedCell, RetrievalIndex, SearchConfig, SearchMode, reciprocal_rank_fusion
from aegis.routing import Resources, Route, RoutingPolicy


SCOPE = LookupScope("region", "income", "2024-25", "statement-3", "crore", ValueKind.TOTAL)
QUERY = QuerySpec(SCOPE)
FIRST = SourceCell(CellAddress(1, 2, 3), "9.10", SCOPE)
POLICY = RoutingPolicy(
    read_and_reverify=Resources(20, 50, 2000),
    generate_and_validate=Resources(10, 15, 1000),
)
BUDGET = Resources(30, 65, 3000)


class StubEncoder:
    tokenizer_id = "stub"

    def __init__(self, max_tokens=512):
        self.max_tokens = max_tokens
        self.encoded_passages = []
        self.query_count = 0

    def count_tokens(self, text):
        return len(text.split())

    def encode_passages(self, texts):
        self.encoded_passages.extend(texts)
        return [(1.0, 0.0) if "Amount: 9.10" in text else (0.0, 2.0) for text in texts]

    def encode_query(self, text):
        self.query_count += 1
        return (1.0, 0.0)


class RetrievalTests(unittest.TestCase):
    def test_rrf_can_promote_rank_nine_and_never_double_counts_duplicates(self):
        target = CellAddress(1, 9, 1)
        competitors = [RankedCell(CellAddress(1, i, 1), 1000 - i) for i in range(1, 9)]
        lexical = [competitors[0], *competitors, RankedCell(target, 1)]
        dense_only = CellAddress(1, 10, 1)
        dense = [RankedCell(target, 0.5), RankedCell(dense_only, 0.1)]
        ranked = reciprocal_rank_fusion(lexical, dense)
        self.assertEqual(len(ranked), 10)
        self.assertEqual(ranked[0].address, target)
        self.assertEqual((ranked[0].bm25_rank, ranked[0].bge_rank), (9, 1))
        self.assertAlmostEqual(ranked[0].score, 1 / 69 + 1 / 61)
        self.assertIn(dense_only, {hit.address for hit in ranked})

    def test_rrf_ties_use_canonical_coordinates(self):
        a = RankedCell(CellAddress(1, 1, 1), 0.1)
        b = RankedCell(CellAddress(1, 2, 1), 50)
        self.assertEqual([hit.address for hit in reciprocal_rank_fusion([b], [a])], [a.address, b.address])

    def test_bm25_distinguishes_codes_and_normalizes_year_dash(self):
        cells = (
            replace(FIRST, scope=replace(SCOPE, concept="grant B-18")),
            replace(
                FIRST, address=CellAddress(1, 3, 3),
                scope=replace(SCOPE, concept="grant B-17", period="2023-24"),
            ),
            replace(
                FIRST, address=CellAddress(1, 4, 3),
                scope=replace(SCOPE, concept="grant B-17"),
            ),
        )
        index = RetrievalIndex(DocumentSnapshot("report", cells))
        matched = index.search("B-17 2024–25", SearchMode.BM25)
        self.assertEqual(matched.bm25[0].address, cells[-1].address)
        self.assertFalse(index.search("unmatchedword", SearchMode.BM25).bm25)

    def test_matching_wrong_scope_in_both_rankings_cannot_authorize_generation(self):
        wrong = replace(FIRST, scope=replace(SCOPE, section="statement-2"))
        index = RetrievalIndex(DocumentSnapshot("report", (wrong,)), StubEncoder())
        trace, result, _ = index.lookup("income 2024-25", QUERY, SearchMode.HYBRID, BUDGET, POLICY)
        self.assertEqual(trace.fused[0].bm25_rank, 1)
        self.assertEqual(trace.fused[0].bge_rank, 1)
        self.assertEqual(trace.citations[0].text, "9.10")
        self.assertEqual(result.gate.reasons, (EvidenceReason.WRONG_SCOPE,))
        self.assertEqual(result.decision.route, Route.READ)

    def test_snapshot_embeddings_are_reused_and_entity_filter_precedes_top_k(self):
        other = replace(FIRST, address=CellAddress(1, 1, 3), scope=replace(SCOPE, entity="other"))
        encoder = StubEncoder()
        index = RetrievalIndex(
            DocumentSnapshot("report", (FIRST, other)), encoder,
            config=SearchConfig(seed_k=1, candidate_k=1),
        )
        for mode in (SearchMode.BGE, SearchMode.HYBRID):
            trace, result, _ = index.lookup("income", QUERY, mode, BUDGET, POLICY)
            self.assertEqual(trace.seeds, (FIRST.address,))
            self.assertEqual(result.gate.plan.value, Decimal("9.10"))
        self.assertEqual(len(encoder.encoded_passages), 2)
        self.assertEqual(encoder.query_count, 2)

    def test_oversized_fragment_is_logged_and_never_partially_packed(self):
        long = SourceCell(
            CellAddress(1, 1, 3), "10000",
            replace(SCOPE, concept="income " + "unrelated " * 45 + "notes"),
        )
        snapshot = DocumentSnapshot("report", (long, FIRST))
        encoder = StubEncoder(max_tokens=20)
        index = RetrievalIndex(snapshot, encoder, config=SearchConfig(packet_tokens=20))
        trace, result, _ = index.lookup("income", QUERY, SearchMode.HYBRID, BUDGET, POLICY)
        self.assertEqual([item.address for item in trace.dense_exclusions], [long.address])
        self.assertEqual([item.address for item in trace.packet_exclusions], [long.address])
        self.assertEqual(trace.citations, (snapshot.cite(FIRST.address),))
        self.assertEqual(len(encoder.encoded_passages), 1)
        self.assertLessEqual(trace.packet_tokens, 20)
        self.assertEqual(result.decision.route, Route.GENERATE)

    def test_ambiguous_lookup_skips_search(self):
        encoder = StubEncoder()
        index = RetrievalIndex(DocumentSnapshot("report", (FIRST,)), encoder)
        spec = replace(QUERY, scope=replace(SCOPE, section=None))
        trace, result, _ = index.lookup("income", spec, SearchMode.HYBRID, BUDGET, POLICY)
        self.assertEqual(result.decision.route, Route.CLARIFY)
        self.assertEqual(trace.citations, ())
        self.assertEqual(encoder.query_count, 0)

    @unittest.skipUnless(os.environ.get("AEGIS_TEST_BGE") == "1", "requires cached BGE weights")
    def test_real_bge_rejects_long_inputs_before_encoding(self):
        from aegis.bge import BGEEncoder, QUERY_PREFIX

        encoder = BGEEncoder(local_files_only=True)
        allowed = "road " * (encoder.max_tokens - encoder.count_tokens(QUERY_PREFIX))
        self.assertEqual(encoder.count_tokens(QUERY_PREFIX + allowed), encoder.max_tokens)
        self.assertEqual(len(encoder.encode_query(allowed)), 768)
        with self.assertRaisesRegex(ValueError, "above its limit"):
            encoder.encode_query(allowed + "road")
        with self.assertRaisesRegex(ValueError, "above its limit"):
            encoder.encode_passages(["road " * encoder.max_tokens])
