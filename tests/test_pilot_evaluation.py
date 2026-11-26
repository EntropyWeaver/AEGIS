import unittest
from copy import deepcopy

from examples.evaluate_pilot import correct


class PilotEvaluationTests(unittest.TestCase):
    def test_citation_version_and_value_are_checked_against_common_labels(self):
        manifest = {"document_id": "table", "snapshot_sha256": "v1"}
        label = {
            "outcome": "answer", "value": "-123.45", "unit": "usd",
            "tolerance": "0", "citations": [[1, 2, 3]],
        }
        row = {"mode": "aegis", "outcome": "answer", "fact": {
            "value": "-123.450", "unit": "usd", "citations": [{
                "document_id": "table", "snapshot_sha256": "v1",
                "address": {"page": 1, "line": 2, "column": 3}, "text": "-123.45",
            }],
        }}
        self.assertTrue(correct(row, label, manifest))
        for field, wrong in (("snapshot_sha256", "other"), ("text", "123.45")):
            with self.subTest(field=field):
                changed = deepcopy(row)
                changed["fact"]["citations"][0][field] = wrong
                self.assertFalse(correct(changed, label, manifest))

    def test_operational_error_is_not_a_correct_abstention(self):
        row = {"mode": "hybrid", "outcome": "error", "fact": None}
        self.assertFalse(correct(row, {"outcome": "abstain"}, {}))
