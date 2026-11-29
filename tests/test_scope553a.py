import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, SourceCell, ValueKind
from aegis.retrieval import RankedCell, SearchMode, SearchTrace, SkippedCell

if find_spec("langgraph") is not None:
    from examples.evaluate_scope553a import COHORTS, evaluate_forced_retrieval, score_retrieval
    from examples.run_scope553a import SCOPE54, main


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ForcedLocalRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = SCOPE54 / "manifest.json"
        gold_path = SCOPE54 / "gold.json"
        stream = io.StringIO()
        with (patch("sys.argv", ["run_scope553a", "--encoder", "fixture"]),
              patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as reads,
              redirect_stdout(stream)):
            main()
        cls.read_paths = [call.args[0] for call in reads.call_args_list]
        cls.records = [json.loads(line) for line in stream.getvalue().splitlines()]
        cls.gold = gold_path.read_bytes()
        cls.cohorts = json.loads(COHORTS.read_bytes())

    def test_runs_three_modes_for_all_cohorts_without_reading_gold(self):
        self.assertNotIn(SCOPE54 / "gold.json", self.read_paths)
        self.assertNotIn(COHORTS, self.read_paths)
        result = evaluate_forced_retrieval(self.records, self.corpus, self.gold, self.cohorts)
        self.assertEqual(len(result["cases"]), 107)
        self.assertEqual({key: group["cases"] for key, group in result["cohorts"].items()}, {
            "missed_answers": 45, "correct_answers": 18, "expected_abstention": 24, "expected_clarification": 20,
        })
        for mode in SearchMode:
            self.assertEqual(result["all"]["by_mode"][mode]["attempted"], 107)
            self.assertEqual(result["cohorts"]["missed_answers"]["by_mode"][mode]["packet_hits"]["denominator"], 45)
            self.assertIsNone(result["cohorts"]["expected_abstention"]["by_mode"][mode]["packet_hits"]["rate"])

    def test_rank_hit_can_be_omitted_from_packet_and_citation_is_validated(self):
        address = CellAddress(1, 1, 1)
        scope = LookupScope("plant", "rotor", "2026", "a", "mm", ValueKind.VALUE)
        snapshot = DocumentSnapshot("source", (SourceCell(address, "70", scope),))
        trace = SearchTrace(bm25=(RankedCell(address, 3.0),), seeds=(address,),
                            packet_exclusions=(SkippedCell(address, 769),))
        run = {"error": None, "elapsed_ms": 1.0, "trace": asdict(trace)}
        score = score_retrieval(run, SearchMode.BM25, snapshot, {address})
        self.assertEqual(score["rank"], 1)
        self.assertFalse(score["packet_hit"])
        forged_span = asdict(snapshot.cite(address)) | {"snapshot_sha256": "incorrect"}
        run["trace"]["citations"] = [forged_span]
        with self.assertRaisesRegex(ValueError, "Invalid evidence packet"):
            score_retrieval(run, SearchMode.BM25, snapshot, {address})

    def test_operational_failure_counts_against_the_cohort(self):
        records = self.records.copy()
        wanted = self.cohorts["groups"]["missed_answers"][0]
        for i, row in enumerate(records):
            if row["type"] == "manifest":
                document_id = row["document_id"]
            if row["type"] == "case" and f"{document_id}/{row['id']}" == wanted:
                records[i] = row | {"retrieval": row["retrieval"] | {
                    "bge": {"error": "TimeoutError", "elapsed_ms": 5.0, "trace": None},
                }}
                break
        else:
            self.fail("Expected a missed answer in the fixture trace")
        result = evaluate_forced_retrieval(records, self.corpus, self.gold, self.cohorts)
        dense = result["cohorts"]["missed_answers"]["by_mode"]["bge"]
        self.assertEqual(dense["operational_failures"], 1)
        self.assertEqual(dense["packet_hits"]["denominator"], 45)

    def test_missing_cases_and_changed_references_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Missing or unexpected questions"):
            evaluate_forced_retrieval(self.records[:-1], self.corpus, self.gold, self.cohorts)
        with self.assertRaisesRegex(ValueError, "frozen corpus and references"):
            evaluate_forced_retrieval(self.records, self.corpus, self.gold + b"\n", self.cohorts)
