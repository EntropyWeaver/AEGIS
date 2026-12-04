"""Post-hoc reorder of citations actually observed in the frozen API replay."""
import argparse
import json
from pathlib import Path

from aegis.evidence import CellAddress
from aegis.retrieval import RetrievalIndex
from aegis.scope_resolution import ScopeResolver
from aegis.navigation import Locator
from aegis.routing import Resources, RoutingPolicy
from aegis.bge import BGEEncoder
from examples import run_read_ablation5 as core
from examples.evaluate_read_ablation5 import aggregate, compare, score
from examples.run_api_new_bank import BANK
from examples.run_read_bank import frozen_bank, make_snapshot
from examples.run_scope553b import _scope_order


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--replay', type=Path, required=True)
    parser.add_argument('--model-path', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if core.sha(args.model_path / 'model.safetensors') != core.WEIGHTS_SHA256:
        raise ValueError('Unexpected BGE checkpoint')
    core.WORKFLOW_BUDGET = Resources(90000, 8224, 10008)
    core.DEMO_POLICY = RoutingPolicy(Resources(80000, 7224, 9008), Resources(1000, 1000, 1000), 'api-new-v1')
    _, source, bank = frozen_bank('stress', BANK)
    docs = {doc['family']: doc for doc in bank['documents']}
    snapshots = {family: make_snapshot(doc) for family, doc in docs.items()}
    encoder = BGEEncoder(model_path=args.model_path, local_files_only=True)
    indexed = {}
    for family, snap in snapshots.items():
        idx = RetrievalIndex(snap, config=core.CONFIG)
        idx._count_tokens = encoder.count_tokens
        indexed[family] = idx
    original_hybrid, original_nav = core.hybrid, core.navigate
    results = []
    try:
        for line in args.replay.read_text().splitlines():
            record = json.loads(line)
            if record.get('type') != 'case' or record.get('subset') != 'stress':
                continue
            snap = snapshots[record['family']]
            base, original = record['arms']['hybrid'], record['arms']['forced_api']
            if not original or original['stages']['navigation']['stop'] != 'complete':
                continue
            question = next(c['text'] for c in docs[record['family']]['cases'] if c['id'] == record['id'])
            hybrid_spans = tuple(snap.cite(CellAddress(**a)) for a in base['packet']['observed'])
            history = original['stages']['navigation']['history']
            addresses = dict.fromkeys(CellAddress(**a) for event in history for a in event['observed'])
            spec = ScopeResolver(snap).resolve(question).spec
            candidates = [snap.cite(address) for address in addresses]
            candidates.sort(key=lambda span: (*_scope_order(Locator(span.address, snap.resolve(span).scope), spec.scope), span.address))
            core.hybrid = lambda index, question, spec: core.Observed(hybrid_spans, base['stages']['hybrid'], True)
            core.navigate = lambda index, question, spec, *, dense, deadline: core.Observed(tuple(candidates), original['stages']['navigation'], True)
            reordered = core.run_arm(indexed[record['family']], ScopeResolver(snap), question, 'hybrid_read')
            results.append({'family': record['family'], 'id': record['id'], 'hybrid': base,
                            'api': original, 'reordered': reordered,
                            'ranked_addresses': [dict(page=s.address.page, line=s.address.line, column=s.address.column) for s in candidates]})
    finally:
        core.hybrid, core.navigate = original_hybrid, original_nav
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'counterfactual.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in results))
    freeze, _, _ = frozen_bank('stress', BANK)
    gold_path = BANK / 'stress-gold.json'
    if core.sha(gold_path) != freeze['sha256'][gold_path.name]:
        raise ValueError('Gold mismatch')
    gold = json.loads(gold_path.read_bytes())
    evaluated = []
    for row in results:
        label, snapshot = gold[row['family']][row['id']], snapshots[row['family']]
        evaluated.append({'id': row['family'] + '/' + row['id'], 'arms': {
            name: score(row[name], label, snapshot) for name in ('hybrid', 'api', 'reordered')}})
    summary = {'n': len(evaluated), 'replay_sha256': core.sha(args.replay),
               'arms': {name: aggregate(evaluated, name) for name in ('hybrid', 'api', 'reordered')},
               'paired': {name: compare(evaluated, name) for name in ('api', 'reordered')}}
    (args.out / 'counterfactual-cases.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in evaluated))
    (args.out / 'counterfactual-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
