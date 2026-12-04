"""Run the frozen pilot with scope-ranked observed API citations."""
import argparse
import copy
import json
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.billing import Ledger, Price
from aegis.navigation import AgentStop, Finish, Grep, Locator, ReadRange, run_agent
from aegis.openai_planner import OpenAIPlanner
from aegis.retrieval import RetrievalIndex
from aegis.routing import Resources, RoutingPolicy
from aegis.scope_resolution import ScopeResolver
from examples import run_read_ablation5 as core
from examples.evaluate_read_ablation5 import aggregate, compare, score
from examples.run_lookup import FIXTURES
from examples.run_read_bank import frozen_bank, make_snapshot
from examples.run_scope553b import _first_locator, _scope_order

BANK = FIXTURES / 'real-crossref'


def chain_stats(run, label):
    def positions(items):
        return {(item['page'], item['line'], item['column']) for item in items}
    evidence = positions(run['packet']['observed'])
    packet = positions(run['packet']['citations'])
    final = positions([span['address'] for span in run['fact']['citations']]) if run['fact'] else set()
    link, target = tuple(label['link_citation']), tuple(label['target_citation'])
    return {'link_observed': link in evidence, 'target_observed': target in evidence,
            'link_packed': link in packet, 'target_packed': target in packet,
            'full_chain_packed': link in packet and target in packet,
            'full_chain_cited': link in final and target in final,
            'strict_verified': run['outcome'] == 'answer' and link in final and target in final}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model-path', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--ledger', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if core.sha(args.model_path / 'model.safetensors') != core.WEIGHTS_SHA256:
        raise ValueError('Unexpected BGE checkpoint')
    price = Price(checked_on='2026-12-04')
    ledger = Ledger(args.ledger, 5_000_000, price)
    before = ledger.totals()
    if before['pending_micros']:
        raise ValueError('Outstanding reservations')
    planner = OpenAIPlanner(ledger)
    core.WORKFLOW_BUDGET = Resources(90000, 8224, 10008)
    core.READ_BUDGET = Resources(80000, 7224, 9008)
    core.DEMO_POLICY = RoutingPolicy(Resources(80000, 7224, 9008), Resources(1000, 1000, 1000), 'api-new-v1')
    local_navigate = core.navigate
    encoder = BGEEncoder(model_path=args.model_path, local_files_only=True)
    adjustments = []

    def adjusted(request):
        reply = planner(request)
        original = reply.action
        action = original
        if isinstance(original, Grep) and request.spec.scope.concept:
            action = Grep(request.spec.scope.concept)
        elif isinstance(original, ReadRange):
            hits = next((exchange.result.locations for exchange in reversed(request.history)
                         if isinstance(exchange.call, Grep) and exchange.result.locations), ())
            if hits:
                anchor = _first_locator(hits, request.spec.scope).address
                action = ReadRange(anchor.page, max(1, anchor.line - 2), anchor.line + 2)
        elif isinstance(original, Finish):
            addresses = tuple(dict.fromkeys(span.address for exchange in request.history
                                           for span in exchange.result.citations))
            action = Finish(addresses[:64])
        adjustments.append({'original': asdict(original), 'original_name': original.name,
                            'applied': asdict(action), 'applied_name': action.name})
        return replace(reply, action=action)

    def api_navigate(index, question, spec, *, dense, deadline):
        agent = run_agent(question, spec, index, adjusted, dense=False, limits=core.LIMITS,
                          budget=core.READ_BUDGET, clock=perf_counter_ns, deadline_ns=deadline,
                          allow_unknown_entity=True)
        ranked = sorted(
            agent.citations,
            key=lambda span: (*_scope_order(Locator(span.address, index.snapshot.resolve(span).scope), spec.scope),
                              span.address),
        )
        if set(ranked) != set(agent.citations):
            raise ValueError('Observed evidence changed during ordering')
        return core.Observed(tuple(ranked), {
            'stop': agent.stop, 'elapsed_ms': agent.elapsed_ms, 'planner_calls': agent.model_calls,
            'tool_calls': agent.tool_calls, 'known_tokens': agent.known_tokens,
            'known_usd_micros': agent.known_usd_micros, 'usage_complete': agent.usage_complete,
            'ranked_observed': [asdict(span.address) for span in ranked],
            'history': [{'tool': asdict(item.call) | {'name': item.call.name},
                         'observed': [asdict(span.address) for span in item.result.citations],
                         'locations': [asdict(loc.address) for loc in item.result.locations],
                         'sections': item.result.sections, 'elapsed_ms': item.elapsed_ms}
                        for item in agent.history]}, agent.stop is AgentStop.COMPLETE)

    raw_path = args.out / 'replay.jsonl'
    try:
        with raw_path.open('x', encoding='utf-8', buffering=1) as stream:
            print(json.dumps({'type': 'manifest', 'ledger_before': before, 'price': asdict(price),
                              'model_sha256': core.sha(args.model_path / 'model.safetensors')}), file=stream)
            for subset in ('natural', 'stress'):
                _, source, dataset = frozen_bank(subset, BANK)
                for doc in dataset['documents']:
                    snapshot = make_snapshot(doc)
                    index = RetrievalIndex(snapshot, encoder, config=core.CONFIG)
                    resolver = ScopeResolver(snapshot)
                    for case in doc['cases']:
                        planner.label = f'{doc["family"]}/{case["id"]}'
                        question = case['text']
                        core.navigate = local_navigate
                        cheap = core.run_arm(index, resolver, question, 'hybrid')
                        local = core.run_arm(index, resolver, question, 'hybrid_read')
                        eligible = cheap['reason'] == 'recoverable_evidence_gap' and not cheap['missing']
                        first_call, first_adjustment = len(planner.events), len(adjustments)
                        core.navigate = api_navigate
                        # Force an additional API path on every case for paired diagnostics.
                        api = core.run_arm(index, resolver, question, 'hybrid_read')
                        selected = copy.deepcopy(api if eligible else cheap)
                        if eligible:
                            selected['elapsed_ms'] += cheap['elapsed_ms']
                        if any(arm['scope'] != cheap['scope'] for arm in (local, selected) if arm):
                            raise ValueError('Mismatched paired scopes')
                        item = {'type': 'case', 'subset': subset, 'family': doc['family'], 'id': case['id'],
                                'snapshot_sha256': snapshot.sha256, 'input_sha256': core.sha(source),
                                'eligible': eligible, 'arms': {'hybrid': cheap, 'local': local,
                                                              'policy': selected, 'forced_api': api},
                                'calls': [asdict(e) for e in planner.events[first_call:]],
                                'adjustments': adjustments[first_adjustment:]}
                        print(json.dumps(item, ensure_ascii=False), file=stream, flush=True)
                        print(f'{subset} {doc["family"]}/{case["id"]} eligible={eligible} calls={len(item["calls"])}', flush=True)
                        if ledger.totals()['pending_micros']:
                            raise RuntimeError('Unknown charge, stopping')
            print(json.dumps({'type': 'ledger', 'totals': ledger.totals()}), file=stream)
    finally:
        planner.close()
        core.navigate = local_navigate
    refs, snapshots = {}, {}
    for subset in ('natural', 'stress'):
        freeze, _, dataset = frozen_bank(subset, BANK)
        gold_path = BANK / f'{subset}-gold.json'
        if core.sha(gold_path) != freeze['sha256'][gold_path.name]:
            raise ValueError('Gold changed')
        refs.update(json.loads(gold_path.read_bytes()))
        snapshots.update({doc['family']: make_snapshot(doc) for doc in dataset['documents']})
    evaluated = []
    for line in raw_path.read_text().splitlines():
        item = json.loads(line)
        if item['type'] != 'case':
            continue
        label, snapshot = refs[item['family']][item['id']], snapshots[item['family']]
        evaluated.append({'id': item['family'] + '/' + item['id'], 'subset': item['subset'],
                          'tag': label['tag'], 'expected': label['outcome'], 'eligible': item['eligible'],
                          'chain': {name: chain_stats(arm, label) if arm else None for name, arm in item['arms'].items()},
                          'arms': {name: score(arm, label, snapshot) if arm else None
                                   for name, arm in item['arms'].items()}})
    groups = {}
    for subset in ('natural', 'stress'):
        rows = [r for r in evaluated if r['subset'] == subset]
        groups[subset] = {'arms': {name: aggregate(rows, name) for name in ('hybrid', 'local', 'policy')},
                          'paired': {name: compare(rows, name) for name in ('local', 'policy')},
                          'eligible': sum(row['eligible'] for row in rows)}
        forced = [row for row in rows if row['arms']['forced_api']]
        if forced:
            groups[subset]['forced_api'] = aggregate(forced, 'forced_api')
            groups[subset]['forced_paired'] = compare(forced, 'forced_api')
    summary = {'ledger_before': before, 'ledger_after': ledger.totals(), 'price': asdict(price),
               'groups': groups, 'replay_sha256': core.sha(raw_path)}
    (args.out / 'cases.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in evaluated))
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
