"""Exercise the four system modes locally with a deterministic fixture planner."""

import argparse
import hashlib
import json
import re
from dataclasses import asdict, replace
from importlib.metadata import version
from pathlib import Path

from aegis.bge import BGEEncoder
from aegis.evidence import QuerySpec
from aegis.navigation import DenseSearch, Finish, Grep, Outline, PlannerReply, PlannerRequest, ReadRange
from aegis.retrieval import RetrievalIndex, SearchConfig
from aegis.routing import Resources
from aegis.workflow import Request, SystemMode, Workflow
from examples.run_lookup import DEMO_BUDGET, DEMO_POLICY, FIXTURES, describe_step, load_snapshot, parse_scope


# Allow the initial hybrid search before reserving the two phase-one stage budgets.
WORKFLOW_BUDGET = DEMO_BUDGET + Resources(1000, 0, 0)


class FixtureEncoder:
    """Deterministic vectors for plumbing tests. Real BGE is available separately."""

    max_tokens = 512
    tokenizer_id = "fixture-word-tokens-v1"

    @staticmethod
    def _tokens(text: str) -> list[str]:
        return re.findall(r"\w+", text.casefold())

    def count_tokens(self, text: str) -> int:
        return len(self._tokens(text))

    def encode_query(self, text: str) -> list[float]:
        vector = [0.0] * 128
        for word in self._tokens(text):
            bucket = hashlib.blake2b(word.encode(), digest_size=1).digest()[0] % len(vector)
            vector[bucket] += 1.0
        return vector

    def encode_passages(self, texts) -> list[list[float]]:
        return [self.encode_query(text) for text in texts]


def fixture_planner(request: PlannerRequest) -> PlannerReply:
    """Use only the question, requested scope and tool results."""
    scope, history = request.spec.scope, request.history
    observed = tuple(dict.fromkeys(
        span.address for exchange in history for span in exchange.result.citations
    ))
    action = Finish(observed)
    if "dense_search" in request.tools:
        if not history:
            action = DenseSearch(request.question)
        elif len(history) == 1:
            labels = (scope.entity, scope.section, scope.concept, scope.period, scope.value_kind, scope.unit)
            action = DenseSearch(" ".join(label for label in labels if label))
    elif not history:
        action = Outline()
    elif len(history) == 1:
        action = Grep(scope.concept or request.question)
    elif len(history) == 2:
        scopes = (scope, replace(scope, unit=None))
        matching = [
            hit.address for hit in history[-1].result.locations
            if hit.scope in scopes
        ]
        if matching:
            first = matching[0]
            lines = [ref.line for ref in matching if ref.page == first.page and first.line <= ref.line <= first.line + 8]
            action = ReadRange(first.page, first.line, max(lines))
    return PlannerReply(action, tokens=0, usd_micros=0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=[*SystemMode, "all"], default="all")
    parser.add_argument("--document", type=Path, default=FIXTURES / "retrieval_report.json")
    parser.add_argument("--queries", type=Path, default=FIXTURES / "workflow_queries.json")
    parser.add_argument("--seed-k", type=int, default=1)
    parser.add_argument("--encoder", choices=["fixture", "bge"], default="fixture")
    parser.add_argument("--offline", action="store_true", help="Use only cached BGE weights")
    args = parser.parse_args()
    modes = list(SystemMode) if args.mode == "all" else [SystemMode(args.mode)]
    snapshot = load_snapshot(args.document)
    query_bytes = args.queries.read_bytes()
    queries = json.loads(query_bytes)
    encoder = None
    if modes != [SystemMode.READ]:
        encoder = BGEEncoder(local_files_only=args.offline) if args.encoder == "bge" else FixtureEncoder()
    config = SearchConfig(seed_k=args.seed_k)
    index = RetrievalIndex(snapshot, encoder, config=config)
    workflow = Workflow(index, DEMO_POLICY, planner=fixture_planner)
    print(json.dumps({
        "type": "manifest", "modes": modes, "document_id": snapshot.document_id,
        "snapshot_sha256": snapshot.sha256, "queries_sha256": hashlib.sha256(query_bytes).hexdigest(),
        "config": asdict(config), "encoder": index.tokenizer_id, "planner": "fixture-v1",
        "langgraph": version("langgraph"), "policy": asdict(DEMO_POLICY),
        "budget": asdict(WORKFLOW_BUDGET), "agent_limits": asdict(workflow.limits),
    }))
    for case in queries["cases"]:
        spec = QuerySpec(parse_scope(queries["query_defaults"] | case["scope"]))
        for mode in modes:
            run = workflow.run(Request(case["text"], spec, mode, WORKFLOW_BUDGET))
            plan, agent = run.answer.plan, run.agent
            fact = None if plan is None else {
                "value": str(plan.value), "unit": plan.scope.unit,
                "citations": [asdict(citation) for citation in plan.citations],
            }
            navigation = None if agent is None else {
                **asdict(agent),
                "history": [
                    {"tool": item.call.name, "arguments": asdict(item.call),
                     "result": asdict(item.result), "elapsed_ms": item.elapsed_ms}
                    for item in agent.history
                ],
            }
            print(json.dumps({
                "type": "lookup", "id": case["id"], "mode": mode, "question": case["text"],
                "scope": asdict(spec.scope), "outcome": run.answer.outcome,
                "reason": run.answer.reason, "fact": fact, "elapsed_ms": run.elapsed_ms,
                "initial_verification": (
                    describe_step(run.initial_verification) if run.initial_verification else None
                ),
                "final_verification": describe_step(run.final_verification) if run.final_verification else None,
                "hybrid": asdict(run.hybrid) if run.hybrid else None, "navigation": navigation,
                "evidence": [asdict(span) for span in run.evidence],
                "events": [asdict(event) for event in run.events],
            }))


if __name__ == "__main__":
    main()
