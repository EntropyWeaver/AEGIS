import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aegis.billing import BudgetDenied, Ledger, Price
from aegis.evidence import LookupScope, QuerySpec, ValueKind
from aegis.navigation import InvalidAction, Outline, PlannerRequest
from aegis.routing import Resources


HAS_OPENAI = find_spec("langchain_openai") is not None
if HAS_OPENAI:
    import httpx
    from aegis.openai_planner import OpenAIPlanner


class LedgerTests(unittest.TestCase):
    def test_pending_limits_new_reservations_after_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "pilot.sqlite"
            price = Price()
            self.assertEqual(price.micros(1800, 0, 256), 2502)
            first = Ledger(path, 2502, price)
            call = first.reserve("query", 1800, 256)
            reopened = Ledger(path, 2502, price)
            with self.assertRaisesRegex(BudgetDenied, "run_cap"):
                reopened.reserve("other", 100, 32)
            reopened.settle(call, input_tokens=500, cached_tokens=200, output_tokens=20,
                            reasoning_tokens=5, response_id="resp_mock")
            self.assertEqual(reopened.totals()["confirmed_micros"], 330)
            self.assertEqual(reopened.totals()["pending_micros"], 0)
            reopened.reserve("other", 100, 32)


@unittest.skipUnless(HAS_OPENAI, "install the openai extra")
class PlannerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name) / "test.sqlite", 500_000, Price())
        self.scope = QuerySpec(LookupScope("entity", "revenue", "2024", "table", "usd", ValueKind.TOTAL))
        self.calls = []
        self.input_count = 500
        self.usage = {
            "input_tokens": 500, "input_tokens_details": {"cached_tokens": 200},
            "output_tokens": 20, "output_tokens_details": {"reasoning_tokens": 5},
            "total_tokens": 520,
        }
        self.action = "outline"
        self.timeout = False

    def mock(self, request):
        body = json.loads(request.content)
        self.calls.append((request.url.path, body))
        if request.url.path.endswith("/input_tokens"):
            return httpx.Response(200, json={"object": "response.input_tokens", "input_tokens": self.input_count})
        if self.timeout:
            raise httpx.ReadTimeout("mock", request=request)
        return httpx.Response(200, json={
            "id": "resp_mock", "object": "response", "created_at": 0, "status": "completed",
            "model": Price().model, "usage": self.usage, "output": [{
                "type": "function_call", "id": "fc_mock", "call_id": "call_mock",
                "name": self.action, "arguments": "{}", "status": "completed",
            }],
        })

    def planner(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
            planner = OpenAIPlanner(self.ledger, transport=httpx.MockTransport(self.mock))
        self.addCleanup(planner.close)
        return planner

    def request(self, tokens=2000):
        return PlannerRequest("What were receipts?", self.scope, (), ("outline",), (),
                              Resources(5000, tokens, 10_008))

    def test_preflight_matches_serialized_payload_and_settles_cache(self):
        result = self.planner()(self.request())
        (_, counted), (_, sent) = self.calls
        self.assertTrue(all(sent[key] == value for key, value in counted.items()))
        self.assertEqual(sent["max_output_tokens"], 256)
        self.assertIs(sent["store"], False)
        self.assertIs(sent["parallel_tool_calls"], False)
        self.assertIsInstance(result.action, Outline)
        self.assertEqual(result.tokens, 520)
        self.assertEqual(result.usd_micros, 330)
        self.assertEqual(self.ledger.totals()["pending_micros"], 0)

    def test_excess_input_does_not_submit_generation(self):
        with self.assertRaisesRegex(BudgetDenied, "token_cap"):
            self.planner()(self.request(tokens=755))
        self.assertEqual([path for path, _ in self.calls], ["/v1/responses/input_tokens"])
        self.assertEqual(self.ledger.totals()["reserved_calls"], 0)

    def test_timeout_keeps_reserve_and_disables_retry(self):
        self.timeout = True
        with self.assertRaises(TimeoutError):
            self.planner()(self.request())
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.ledger.totals()["pending_micros"], 1527)

    def test_missing_usage_remains_pending(self):
        self.usage = None
        result = self.planner()(self.request())
        self.assertIsNone(result.usd_micros)
        self.assertEqual(self.ledger.totals()["pending_micros"], 1527)

    def test_unexpected_action_still_settles_known_usage(self):
        self.action = "grep"
        result = self.planner()(self.request())
        self.assertIsInstance(result.action, InvalidAction)
        self.assertEqual(self.ledger.totals()["confirmed_micros"], 330)
