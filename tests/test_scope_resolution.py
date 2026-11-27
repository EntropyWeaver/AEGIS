import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from aegis.evidence import CellAddress, DocumentSnapshot, LookupScope, SourceCell, ValueKind
from aegis.retrieval import RetrievalIndex, ScopeCatalog
from aegis.routing import Resources
from aegis.scope_resolution import ResolutionBasis, ScopeResolver
from examples.run_lookup import DEMO_POLICY


HAS_GRAPH = find_spec("langgraph") is not None
if HAS_GRAPH:
    from aegis.workflow import Request, SystemMode, TextStrategy, Workflow
    from examples.evaluate_scope54 import _observe, evaluate_text_scope
    from examples.run_scope54 import SCOPE54, main
    from examples.run_workflow import WORKFLOW_BUDGET, FixtureEncoder, describe_run, fixture_planner


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.scope = LookupScope("aster workshop", "rotor length", "edition 3", "north wing", "mm", ValueKind.VALUE)
        self.cell = SourceCell(CellAddress(1, 1, 1), "70", self.scope)
        self.question = "What is the rotor length for the north wing in millimetres in edition 3?"

    def test_labels_resolve_without_consulting_cell_values(self):
        first = ScopeResolver(DocumentSnapshot("manual", (self.cell,))).resolve(self.question)
        second = ScopeResolver(DocumentSnapshot("manual", (replace(self.cell, text="25"),))).resolve(self.question)
        self.assertEqual(first, second)
        self.assertEqual(first.spec.scope, self.scope)
        self.assertIs(first.spec.scope.value_kind, ValueKind.VALUE)

    def test_unknown_qualifiers_override_document_defaults(self):
        resolver = ScopeResolver(DocumentSnapshot("manual", (self.cell,)))
        for field, text in (
            ("period", self.question.replace("edition 3", "edition 99")),
            ("section", self.question.replace("north wing", "south wing")),
            ("unit", "What rotor length is reported in fathoms?"),
            ("entity", "What rotor length is reported for site Helios?"),
        ):
            with self.subTest(field=field):
                result = resolver.resolve(text)
                matches = {item.field: item for item in result.fields}
                self.assertIs(matches[field].basis, ResolutionBasis.UNRECOGNIZED)
                self.assertIsNone(getattr(result.spec.scope, field))

    def test_multiple_periods_or_negation_do_not_produce_a_complete_scope(self):
        newer = replace(self.cell, address=CellAddress(1, 2, 1), scope=replace(self.scope, period="edition 4"))
        resolver = ScopeResolver(DocumentSnapshot("manual", (self.cell, newer)))
        self.assertIsNone(resolver.resolve("What is the rotor length in the north wing?").spec.scope.period)
        for text in ("edition 3 and 4", "edition 3 or edition 4", "edition 3 excluding edition 4"):
            result = resolver.resolve(self.question.replace("edition 3", text))
            self.assertTrue(result.spec.scope.missing_fields())

    def test_registry_requires_anchored_identifier(self):
        base = LookupScope("registry", "name", "snapshot", "udp", "port", ValueKind.VALUE)
        cells = tuple(SourceCell(CellAddress(1, i, 1), str(i), replace(base, concept=label))
                      for i, label in enumerate(("name", "time", "imap"), 1))
        resolver = ScopeResolver(DocumentSnapshot("ports", cells))
        for text in ("Which UDP port handles a DNS name resolution?",
                     "What is the UDP port for encrypted imap sessions?",
                     "Where can time synchronization use a UDP port?"):
            self.assertIsNone(resolver.resolve(text).spec.scope.concept)
        self.assertEqual(resolver.resolve("What UDP port is assigned to service imap?").spec.scope.concept, "imap")


@unittest.skipUnless(HAS_GRAPH, "install the graph extra")
class TextWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.scope = LookupScope("plant", "rotor length", "edition 3", "north wing", "mm", ValueKind.VALUE)
        other = replace(self.scope, section="south wing")
        self.snapshot = DocumentSnapshot("manual", (
            SourceCell(CellAddress(1, 1, 1), "70", self.scope),
            SourceCell(CellAddress(1, 2, 1), "73", other),
        ))
        self.index = RetrievalIndex(self.snapshot, FixtureEncoder())
        self.resolver = ScopeResolver(self.snapshot)
        self.catalog = ScopeCatalog(self.snapshot, complete=True)
        self.workflow = Workflow(self.index, DEMO_POLICY, planner=fixture_planner, scope_catalog=self.catalog)

    def test_unresolved_section_stops_every_strategy_before_search(self):
        with (patch.object(self.index, "search") as search, patch.object(self.index, "pack_scope") as pack):
            for strategy in TextStrategy:
                run = self.workflow.run_text("What is the rotor length?", WORKFLOW_BUDGET, self.resolver,
                                             strategy=strategy).run
                self.assertEqual(run.answer.outcome, "clarify")
                self.assertEqual(run.events[0].stage, "resolve_scope")
        search.assert_not_called()
        pack.assert_not_called()

    def test_resolver_wall_time_consumes_request_budget(self):
        now = 0

        def clock():
            return now

        class SlowResolver(ScopeResolver):
            def resolve(self, question):
                nonlocal now
                now += 10_000_000
                return super().resolve(question)

        workflow = Workflow(self.index, DEMO_POLICY, scope_catalog=self.catalog, clock=clock)
        with patch.object(self.index, "search") as search:
            run = workflow.run_text(
                "Rotor length for north wing, edition 3", Resources(5, 3000, 3000),
                SlowResolver(self.snapshot), strategy=TextStrategy.HYBRID_READ,
            ).run
        self.assertEqual(run.answer.reason, "budget_exhausted")
        self.assertEqual(run.elapsed_ms, 10)
        search.assert_not_called()

    def test_evaluator_detects_valid_citations_for_an_incorrect_intent(self):
        question = {"id": "wrong-scope", "text": "Give rotor length for north wing, edition 3."}
        incorrect_interpretation = question["text"].replace("north", "south")
        runs = {}
        for strategy in TextStrategy:
            result = self.workflow.run_text(incorrect_interpretation, WORKFLOW_BUDGET, self.resolver, strategy=strategy)
            self.assertEqual(result.run.answer.outcome, "answer")
            request = Request(question["text"], result.resolution.spec, SystemMode.AEGIS, WORKFLOW_BUDGET)
            runs[strategy] = describe_run(question["id"], request, result.run) | {
                "mode": strategy, "resolution": [item.basis for item in result.resolution.fields],
            }
        label = {
            "outcome": "answer", "tag": "scope", "scope": asdict(self.scope),
            "value": "70", "unit": "mm", "tolerance": "0", "citations": [[1, 1, 1]],
        }
        manifest = {"document_id": "manual", "group": "fixture", "snapshot_sha256": self.snapshot.sha256}
        observation = _observe({"id": question["id"], "runs": runs}, question, label, manifest, self.snapshot)
        self.assertTrue(all(observation["grounded"].values()))
        self.assertFalse(any(observation["correct"].values()))

    def test_runner_reads_text_only_and_evaluator_reports_the_regression(self):
        stream = io.StringIO()
        corpus = SCOPE54 / "manifest.json"
        gold_path = SCOPE54 / "gold.json"
        with (patch("sys.argv", ["run_scope54", "--encoder", "fixture"]),
              patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as reads,
              redirect_stdout(stream)):
            main()
        self.assertNotIn(gold_path, [call.args[0] for call in reads.call_args_list])
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        gold = json.loads(gold_path.read_bytes())
        report = evaluate_text_scope(records, corpus, gold)
        self.assertEqual(len(report["cases"]), 107)
        for case in report["cases"]:
            if case["id"] in {"iana-ports/dns", "iana-ports/time", "iana-ports/mail-tls"}:
                self.assertEqual(set(case["outcomes"].values()), {"clarify"})
        records[1]["questions_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Unexpected trace manifest"):
            evaluate_text_scope(records, corpus, gold)
