"""Compare hybrid answers with a complete same-snapshot provenance gate."""
import argparse
import copy
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import QuerySpec, verify_lookup
from aegis.retrieval import RetrievalIndex, ScopeCatalog
from aegis.scope_resolution import ScopeResolver
from examples.evaluate_read_ablation5 import aggregate, compare, score
from examples.run_lookup import FIXTURES, parse_scope
from examples.run_read_ablation5 import CONFIG, WEIGHTS_SHA256, run_arm, sha
from examples.run_read_bank import frozen_bank, make_snapshot


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model-path', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if sha(args.model_path / 'model.safetensors') != WEIGHTS_SHA256:
        raise ValueError('Unexpected BGE checkpoint')
    args.out.mkdir(parents=True, exist_ok=True)
    encoder = BGEEncoder(model_path=args.model_path, local_files_only=True)
    raw = []
    snapshots = {}
    selections = [('read-bank', 'development'), ('read-bank', 'sealed'),
                  ('read-real', 'real'), ('read-real', 'stress')]
    for bank, split in selections:
        bank_dir = FIXTURES / bank
        freeze, input_path, dataset = frozen_bank(split, bank_dir)
        for doc in dataset['documents']:
            snapshot = make_snapshot(doc)
            snapshots[(bank, split, doc['family'])] = snapshot
            index = RetrievalIndex(snapshot, encoder, config=CONFIG)
            catalog = ScopeCatalog(snapshot)
            resolver = ScopeResolver(snapshot)
            for case in doc['cases']:
                baseline = run_arm(index, resolver, case['text'], 'hybrid')
                guarded = copy.deepcopy(baseline)
                started = perf_counter_ns()
                details = {'checked': False, 'candidate_count': 0, 'reasons': []}
                if baseline['outcome'] == 'answer':
                    spec = QuerySpec(parse_scope(baseline['scope']))
                    candidates = catalog.candidates(spec.scope)
                    spans = tuple(snapshot.cite(address) for address in candidates)
                    gate = verify_lookup(spec, snapshot, spans)
                    details = {'checked': True, 'candidate_count': len(candidates),
                               'reasons': list(gate.reasons), 'status': gate.status,
                               'addresses': [asdict(address) for address in candidates]}
                    if gate.plan is None:
                        guarded['outcome'] = 'abstain'
                        guarded['reason'] = gate.reasons[0]
                        guarded['fact'] = None
                    elif gate.plan.value != Decimal(baseline['fact']['value']):
                        guarded['outcome'] = 'abstain'
                        guarded['reason'] = 'catalog_value_mismatch'
                        guarded['fact'] = None
                details['elapsed_ms'] = (perf_counter_ns() - started) / 1e6
                guarded['elapsed_ms'] += details['elapsed_ms']
                raw.append({'bank': bank, 'split': split, 'family': doc['family'],
                            'id': case['id'], 'snapshot_sha256': snapshot.sha256,
                            'input_sha256': sha(input_path), 'guard': details,
                            'arms': {'hybrid': baseline, 'guarded': guarded}})
    raw_path = args.out / 'replay.jsonl'
    raw_path.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in raw))
    results = {}
    evaluated = []
    for bank, split in selections:
        bank_dir = FIXTURES / bank
        freeze, _, _ = frozen_bank(split, bank_dir)
        gold_path = bank_dir / f'{split}-gold.json'
        if sha(gold_path) != freeze['sha256'][gold_path.name]:
            raise ValueError('Gold changed')
        gold = json.loads(gold_path.read_bytes())
        rows = []
        for row in raw:
            if (row['bank'], row['split']) != (bank, split):
                continue
            label = gold[row['family']][row['id']]
            snapshot = snapshots[(bank, split, row['family'])]
            rows.append({'id': f"{row['family']}/{row['id']}",
                         'arms': {name: score(arm, label, snapshot)
                                  for name, arm in row['arms'].items()}})
        results[f'{bank}/{split}'] = {'arms': {arm: aggregate(rows, arm) for arm in ('hybrid', 'guarded')},
                                       'paired': compare(rows, 'guarded')}
        evaluated.extend(rows)
    (args.out / 'cases.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in evaluated))
    (args.out / 'summary.json').write_text(json.dumps(results, indent=2) + '\n')
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
