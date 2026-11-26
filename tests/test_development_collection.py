import io
import json
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch


HAS_GRAPH = find_spec("langgraph") is not None
if HAS_GRAPH:
    from examples.evaluate_dev52 import evaluate_collection
    from examples.run_dev52 import DEV52, main


@unittest.skipUnless(HAS_GRAPH, "install the graph extra")
class DevelopmentCollectionTests(unittest.TestCase):
    def test_collection_runner_and_evaluator_keep_labels_out_of_inference(self):
        stream = io.StringIO()
        manifest_path = DEV52 / "manifest.json"
        with (
            patch("sys.argv", ["run_dev52", "--encoder", "fixture"]),
            patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as reads,
            redirect_stdout(stream),
        ):
            main()
        gold_path = DEV52 / "gold.json"
        self.assertNotIn(gold_path, [call.args[0] for call in reads.call_args_list])
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        report = evaluate_collection(rows, manifest_path, json.loads(gold_path.read_bytes()))
        self.assertEqual(len(report["by_document"]), 6)
        self.assertEqual(len(report["cases"]), 72)
        self.assertEqual(report["by_arm"]["expand_read"]["correct"]["denominator"], 72)
        self.assertEqual(report["narrow_routing"]["read_observation_rate"]["numerator"], 60)

        rows[1]["snapshot_sha256"] = "invalid"
        with self.assertRaisesRegex(ValueError, "Unexpected inputs"):
            evaluate_collection(rows, manifest_path, json.loads(gold_path.read_bytes()))
