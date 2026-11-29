import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, QuerySpec, SourceCell, ValueKind
from aegis.navigation import AgentLimits, NavigationTools, Outline
from aegis.retrieval import RetrievalIndex

if find_spec("langgraph") is not None:
    from examples.evaluate_scope553a import COHORTS
    from examples.evaluate_scope553b import evaluate_forced_read, score_read
    from examples.run_scope54 import SCOPE54, FixtureEncoder
    from examples.run_scope553a import main as run_local
    from examples.run_scope553b import choose_anchor, main as run_read, read_evidence


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ForcedReadTests(unittest.TestCase):
    def setUp(self):
        scope = LookupScope("plant", "rated capacity", "2026", "north wing", "kg", ValueKind.VALUE)
        self.cell = SourceCell(CellAddress(1, 4, 1), "150", scope)
        other = SourceCell(CellAddress(1, 1, 1), "40", replace(scope, entity="other", section="south wing"))
        nearby = SourceCell(CellAddress(1, 5, 1), "70", replace(scope, concept="rotor weight"))
        self.snapshot = DocumentSnapshot("source", (other, self.cell, nearby))
        self.index = RetrievalIndex(self.snapshot, FixtureEncoder())
        self.spec = QuerySpec(replace(scope, entity=None, concept=None))

    def test_unknown_entity_uses_all_document_cells_only_after_opt_in(self):
        original = NavigationTools(self.index, self.spec, AgentLimits()).execute(Outline())
        diagnostic = NavigationTools(self.index, self.spec, AgentLimits(),
                                     allow_unknown_entity=True).execute(Outline())
        known = NavigationTools(self.index, QuerySpec(self.cell.scope), AgentLimits(),
                                allow_unknown_entity=True).execute(Outline())
        self.assertEqual(original.sections, ())
        self.assertEqual(diagnostic.sections, ("north wing", "south wing"))
        self.assertEqual(known.sections, ("north wing",))

    def test_question_anchor_and_window_prioritize_known_scope(self):
        self.assertEqual(choose_anchor("What is the capacity?", ()), "capacity")
        self.assertIsNone(choose_anchor("What is it and when?", ()))
        run = read_evidence(self.index, "What is the capacity?", self.spec)
        self.assertEqual([item["tool"] for item in run["history"]], ["outline", "grep", "read_range"])
        self.assertEqual(run["history"][-1]["arguments"], {"page": 1, "start_line": 2, "end_line": 6})
        self.assertEqual(run["packet"]["citations"][0], asdict(self.snapshot.cite(self.cell.address)))
        self.assertEqual(run["planner_calls"], 4)
        self.assertLessEqual(run["packet"]["tokens"], 768)
        score, _ = score_read(run, self.snapshot, {self.cell.address})
        self.assertTrue(score["located_hit"] and score["read_hit"] and score["packet_hit"])

    def test_localized_citation_is_not_read_without_read_range(self):
        run = read_evidence(self.index, "What is the capacity?", self.spec)
        run["history"] = run["history"][:2]
        run.update(stop="deadline", tool_calls=2, planner_calls=3,
                   packet={"seeds": [], "citations": [], "tokens": 0})
        score, _ = score_read(run, self.snapshot, {self.cell.address})
        self.assertTrue(score["located_hit"])
        self.assertFalse(score["read_hit"])
        self.assertFalse(score["packet_hit"])

    def test_read_citation_omitted_by_packing_and_forged_packet(self):
        run = read_evidence(self.index, "What is the capacity?", self.spec)
        run["packet"] = run["packet"] | {"citations": [], "tokens": 0}
        score, _ = score_read(run, self.snapshot, {self.cell.address})
        self.assertTrue(score["read_hit"])
        self.assertFalse(score["packet_hit"])
        run["packet"]["tokens"] = 769
        with self.assertRaisesRegex(ValueError, "READ evidence packet"):
            score_read(run, self.snapshot, {self.cell.address})
        run["packet"]["tokens"] = 1
        run["packet"]["citations"] = [asdict(self.snapshot.cite(CellAddress(1, 1, 1)))]
        with self.assertRaisesRegex(ValueError, "unobserved READ evidence"):
            score_read(run, self.snapshot, {self.cell.address})

    def test_current_corpus_is_paired_without_reading_gold_during_inference(self):
        traces = []
        gold_path = SCOPE54 / "gold.json"
        for entry in (run_local, run_read):
            stream = io.StringIO()
            with (patch("sys.argv", ["runner", "--encoder", "fixture"]),
                  patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as reads,
                  redirect_stdout(stream)):
                entry()
            read_paths = [call.args[0] for call in reads.call_args_list]
            self.assertNotIn(gold_path, read_paths)
            self.assertNotIn(COHORTS, read_paths)
            traces.append([json.loads(line) for line in stream.getvalue().splitlines()])
        local, read = traces
        raw_gold = gold_path.read_bytes()
        cohorts = json.loads(COHORTS.read_bytes())
        report = evaluate_forced_read(read, local, SCOPE54 / "manifest.json", raw_gold, cohorts)
        self.assertEqual(len(report["cases"]), 107)
        self.assertEqual(report["cohorts"]["missed_answers"]["stage_hits"]["packet"]["denominator"], 45)
        self.assertIsNone(report["cohorts"]["expected_clarification"]["stage_hits"]["packet"]["rate"])
        read[2]["entity_filter"] = "wrong"
        with self.assertRaisesRegex(ValueError, "READ inputs differ"):
            evaluate_forced_read(read, local, SCOPE54 / "manifest.json", raw_gold, cohorts)
