"""Small paired API pilot over frozen public and synthetic tables."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.billing import Ledger, Price
from aegis.navigation import AgentStop, run_agent
from aegis.openai_planner import OpenAIPlanner
from aegis.retrieval import RetrievalIndex
from aegis.routing import Resources, RoutingPolicy
from aegis.scope_resolution import ScopeResolver
from examples import run_read_ablation5 as core
from examples.evaluate_read_ablation5 import aggregate, compare, score
from examples.run_lookup import FIXTURES
from examples.run_read_bank import frozen_bank, make_snapshot

# Selection is frozen by case ID and source before the API run.
MATRIX = (("read-bank", "sealed", None), ("read-real", "real", {"sample-01", "sample-02"}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cap-micros", type=int, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if core.sha(args.model_path / "model.safetensors") != core.WEIGHTS_SHA256:
        raise ValueError("Unexpected BGE checkpoint")
    price = Price(checked_on="2026-12-04")
    ledger = Ledger(args.out / "ledger.sqlite", args.cap_micros, price)
    if ledger.totals()["reserved_calls"]:
        raise ValueError("Use a new empty run directory")
    planner = OpenAIPlanner(ledger)
    core.WORKFLOW_BUDGET = Resources(90000, 8224, 10008)
    core.READ_BUDGET = Resources(80000, 7224, 9008)
    core.DEMO_POLICY = RoutingPolicy(Resources(80000, 7224, 9008), Resources(1000, 1000, 1000), "api4-v1")
    encoder = BGEEncoder(model_path=args.model_path, local_files_only=True)

    def navigate(index, question, spec, *, dense, deadline):
        agent = run_agent(question, spec, index, planner, dense=False, limits=core.LIMITS,
                          budget=core.READ_BUDGET, clock=perf_counter_ns, deadline_ns=deadline,
                          allow_unknown_entity=True)
        return core.Observed(agent.citations, {
            "stop": agent.stop, "elapsed_ms": agent.elapsed_ms, "planner_calls": agent.model_calls,
            "tool_calls": agent.tool_calls, "known_tokens": agent.known_tokens,
            "known_usd_micros": agent.known_usd_micros, "usage_complete": agent.usage_complete,
            "history": [{"tool": asdict(item.call) | {"name": item.call.name},
                         "observed": [asdict(span.address) for span in item.result.citations],
                         "locations": [asdict(location.address) for location in item.result.locations],
                         "sections": item.result.sections, "elapsed_ms": item.elapsed_ms}
                        for item in agent.history],
        }, agent.stop is AgentStop.COMPLETE)

    core.navigate = navigate
    raw_path = args.out / "replay.jsonl"
    try:
        with raw_path.open("x", encoding="utf-8", buffering=1) as stream:
            for bank, split, selection in MATRIX:
                bank_path = FIXTURES / bank
                _, input_path, dataset = frozen_bank(split, bank_path)
                print(json.dumps({"type": "manifest", "bank": bank, "split": split,
                                  "input_sha256": core.sha(input_path), "price": asdict(price),
                                  "cap_micros": args.cap_micros, "budget": asdict(core.WORKFLOW_BUDGET)}), file=stream)
                for doc in dataset["documents"]:
                    snapshot = make_snapshot(doc)
                    index = RetrievalIndex(snapshot, encoder, config=core.CONFIG)
                    resolver = ScopeResolver(snapshot)
                    cases = [case for case in doc["cases"] if selection is None or case["id"] in selection]
                    for case in cases:
                        question = case["text"]
                        planner.label = f"{doc['family']}/{case['id']}"
                        start = len(planner.events)
                        cheap = core.run_arm(index, resolver, question, "hybrid")
                        escalated = core.run_arm(index, resolver, question, "hybrid_read")
                        if cheap["scope"] != escalated["scope"]:
                            raise ValueError("Scope changed between matched arms")
                        calls = [asdict(event) for event in planner.events[start:]]
                        row = {"type": "case", "bank":bank, "split":split, "family":doc["family"],
                               "id":case["id"], "snapshot_sha256":snapshot.sha256,
                               "arms":{"hybrid":cheap, "hybrid_read":escalated}, "calls":calls}
                        print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
                        print(f"{planner.label} {escalated['outcome']} {len(calls)} calls", flush=True)
                        totals = ledger.totals()
                        if totals["pending_micros"]:
                            raise RuntimeError("Unknown usage: halt with reservation retained")
            print(json.dumps({"type":"ledger", **ledger.totals()}), file=stream)
    finally:
        planner.close()

    refs = {}
    snapshots = {}
    for bank, split, _ in MATRIX:
        bank_path = FIXTURES / bank
        freeze, _, dataset = frozen_bank(split, bank_path)
        gold_path = bank_path / f"{split}-gold.json"
        if core.sha(gold_path) != freeze["sha256"][gold_path.name]:
            raise ValueError("Reference changed")
        refs.update(json.loads(gold_path.read_bytes()))
        snapshots.update({doc["family"]:make_snapshot(doc) for doc in dataset["documents"]})
    rows = []
    for line in raw_path.read_text().splitlines():
        raw = json.loads(line)
        if raw["type"] != "case":
            continue
        label = refs[raw["family"]][raw["id"]]
        snap = snapshots[raw["family"]]
        rows.append({"id":f"{raw['family']}/{raw['id']}", "expected":label["outcome"],
                     "arms":{arm:score(run,label,snap) for arm,run in raw["arms"].items()}})
    result = {"n":len(rows), "ledger":ledger.totals(), "price":asdict(price),
              "arms":{arm:aggregate(rows,arm) for arm in ("hybrid","hybrid_read")},
              "paired":compare(rows,"hybrid_read"),"replay_sha256":core.sha(raw_path)}
    (args.out/"summary.json").write_text(json.dumps(result,indent=2)+"\n")
    (args.out/"cases.jsonl").write_text("".join(json.dumps(row)+"\n" for row in rows))


if __name__ == "__main__":
    main()
