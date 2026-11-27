import io
import json
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aegis.evidence import QuerySpec
from examples.run_lookup import parse_scope

if find_spec("langgraph") is not None:
    from aegis.workflow import TextStrategy
    from examples.evaluate_scope552 import evaluate_scope_oracle
    from examples.run_scope54 import SCOPE54
    from examples.run_scope552 import AnnotatedScopeResolver, main


@unittest.skipUnless(find_spec("langgraph") is not None, "install the graph extra")
class ScopeOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = SCOPE54 / "manifest.json"
        cls.raw_gold = (SCOPE54 / "gold.json").read_bytes()
        cls.records = cls.run_experiment()

    @staticmethod
    def run_experiment(*options):
        stream = io.StringIO()
        with patch("sys.argv", ["run_scope552", "--encoder", "fixture", *options]), redirect_stdout(stream):
            main()
        return [json.loads(line) for line in stream.getvalue().splitlines()]

    def test_oracle_is_bound_to_one_question_and_requires_complete_scope(self):
        scope = json.loads(self.raw_gold)["iana-ports"]["dns"]["scope"]
        resolver = AnnotatedScopeResolver("sha", "question A", QuerySpec(parse_scope(scope)))
        self.assertEqual(resolver.resolve("question A").spec.scope, parse_scope(scope))
        with self.assertRaisesRegex(ValueError, "different question"):
            resolver.resolve("question B")
        with self.assertRaisesRegex(ValueError, "complete scope"):
            AnnotatedScopeResolver("sha", "question A", QuerySpec(parse_scope(scope | {"section": None})))

    def test_pairs_and_partial_controls_use_separate_denominators(self):
        report = evaluate_scope_oracle(self.records, self.corpus, self.raw_gold)
        self.assertEqual(report["eligible_cases"], 87)
        self.assertEqual(len(report["partial_reference_controls"]), 20)
        self.assertTrue(all(c["expected_outcome"] == "clarify" for c in report["partial_reference_controls"]))
        for arm in TextStrategy:
            entry = report["strategies"][arm]
            self.assertEqual(entry["inferred"]["correct"]["denominator"], 87)
            self.assertEqual(entry["oracle"]["correct"]["denominator"], 87)
            self.assertEqual(entry["answerable_rescue"]["denominator"], 45)
            self.assertGreater(entry["oracle"]["correct"]["numerator"], entry["inferred"]["correct"]["numerator"])

    def test_corrupt_oracle_inputs_are_rejected(self):
        records = self.records.copy()
        case_index = next(i for i, row in enumerate(records) if row.get("oracle_runs"))
        records[case_index] = records[case_index] | {"oracle_runs": None}
        with self.assertRaisesRegex(ValueError, "Invalid or missing oracle scope"):
            evaluate_scope_oracle(records, self.corpus, self.raw_gold)
        with self.assertRaisesRegex(ValueError, "frozen gold"):
            evaluate_scope_oracle(self.records, self.corpus, self.raw_gold + b"\n")

    def test_reference_value_and_citations_cannot_affect_oracle_output(self):
        labels = json.loads(self.raw_gold)
        labels["iana-ports"]["dns"].update(value="-1234567", citations=[[99, 99, 99]])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "gold.json"
            path.write_text(json.dumps(labels), encoding="utf-8")
            modified = self.run_experiment("--gold", str(path))
        for records in (self.records, modified):
            dns = next(row for row in records if row.get("id") == "dns")
            answer = dns["oracle_runs"][TextStrategy.SCOPE_ONLY]["fact"]
            self.assertEqual(answer["value"], "53")
