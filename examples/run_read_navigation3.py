"""Factorial replay of READ search and locator selection with frozen hybrid packets."""
import argparse
import copy
import gzip
import json
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter_ns

from aegis.bge import BGEEncoder
from aegis.evidence import CellAddress, DocumentSnapshot, QuerySpec, verify_lookup
from aegis.lookup import evaluate_lookup
from aegis.navigation import AgentLimits, Grep, NavigationTools, ReadRange
from aegis.retrieval import RetrievalIndex
from aegis.routing import Route
from examples.evaluate_read_ablation5 import aggregate, compare, score
from examples.run_lookup import DEMO_BUDGET, DEMO_POLICY, FIXTURES, parse_scope
from examples.run_read_ablation5 import CONFIG, VETOES, WEIGHTS_SHA256, combine, sha
from examples.run_read_bank import frozen_bank, make_snapshot
from examples.run_scope553b import _first_locator

ARMS = ('api_first', 'concept_first', 'api_scope', 'concept_scope')


def run(snapshot, index, base, query, rank):
    start = perf_counter_ns()
    spec = QuerySpec(parse_scope(base['scope']))
    tools = NavigationTools(index, spec, AgentLimits(), allow_unknown_entity=True)
    locations = tools.execute(Grep(query)).locations if query else ()
    anchor = (_first_locator(locations, spec.scope) if rank else locations[0]) if locations else None
    observation = tools.execute(ReadRange(anchor.address.page, max(1, anchor.address.line - 2),
                                          anchor.address.line + 2)) if anchor else None
    read = observation.citations if observation and len(observation.citations) <= 64 else ()
    hybrid = tuple(snapshot.cite(CellAddress(**a)) for a in base['packet']['observed'])
    observed = combine(hybrid, read)
    citations, skipped, tokens = index._pack(tuple(span.address for span in observed[:CONFIG.seed_k]))
    gate = verify_lookup(spec, snapshot, observed)
    verified = evaluate_lookup(spec, snapshot, citations, DEMO_BUDGET, DEMO_POLICY)
    vetoes = VETOES.intersection(gate.reasons)
    outcome, reason, plan = 'abstain', verified.decision.reason, None
    if observation and len(observation.citations) > 64:
        reason = 'evidence_limit'
    elif verified.decision.route is Route.CLARIFY:
        outcome = 'clarify'
    elif vetoes:
        reason = sorted(vetoes)[0]
    elif verified.decision.route is Route.GENERATE:
        outcome, plan = 'answer', verified.gate.plan
    output = copy.deepcopy(base)
    output.update(outcome=outcome, reason=reason, gate=verified.gate.status,
                  gate_reasons=list(verified.gate.reasons), observed_gate=gate.status,
                  observed_gate_reasons=list(gate.reasons),
                  fact={'value': str(plan.value), 'unit': plan.scope.unit,
                        'citations': [asdict(span) for span in plan.citations]} if plan else None,
                  packet={'observed': [asdict(span.address) for span in observed],
                          'citations': [asdict(span.address) for span in citations],
                          'token_exclusions': [asdict(x) for x in skipped], 'tokens': tokens})
    return {'run': output, 'query': query, 'candidates': [asdict(x.address) for x in locations],
            'anchor': asdict(anchor.address) if anchor else None,
            'read': [asdict(x.address) for x in read], 'navigation_ms': (perf_counter_ns()-start)/1e6}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--api-replay', type=Path, required=True)
    parser.add_argument('--model-path', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if sha(args.model_path / 'model.safetensors') != WEIGHTS_SHA256:
        raise ValueError('BGE checkpoint mismatch')
    args.out.mkdir(parents=True, exist_ok=True)
    text = gzip.decompress(args.api_replay.read_bytes()).decode() if args.api_replay.suffix == '.gz' else args.api_replay.read_text()
    api = {(r['family'], r['id']): r for line in text.splitlines()
           if (r := json.loads(line)).get('type') == 'case' and r.get('bank') == 'read-bank'}
    root = FIXTURES / 'read-bank'
    freeze, path, bank = frozen_bank('sealed', root)
    encoder = BGEEncoder(model_path=args.model_path, local_files_only=True)
    raw, snapshots = [], {}
    for doc in bank['documents']:
        snapshot = make_snapshot(doc)
        snapshots[doc['family']] = snapshot
        index = RetrievalIndex(snapshot, config=CONFIG)
        index._count_tokens = encoder.count_tokens
        for case in doc['cases']:
            record = api[(doc['family'], case['id'])]
            if record['snapshot_sha256'] != snapshot.sha256:
                raise ValueError('API snapshot mismatch')
            base = record['arms']['hybrid']
            history = record['arms']['hybrid_read']['stages']['navigation']['history']
            grep = next((h['tool']['query'] for h in history if h['tool']['name'] == 'grep'), '')
            concept = base['scope']['concept'] or ''
            variants = {name: run(snapshot, index, base, concept if name.startswith('concept') else grep,
                                  name.endswith('scope')) for name in ARMS}
            if variants['api_first']['candidates'] != variants['api_scope']['candidates'] or variants['concept_first']['candidates'] != variants['concept_scope']['candidates']:
                raise ValueError('Candidates changed in choice ablation')
            raw.append({'family': doc['family'], 'id': case['id'], 'snapshot_sha256': snapshot.sha256,
                        'base': base, 'api': record['arms']['hybrid_read'], 'variants': variants})
    # Move the exact-scope cell to the last matching locator and preserve frozen seeds.
    shuffled = []
    for row in raw:
        if not row['id'].startswith('cross-reference'):
            continue
        snapshot = snapshots[row['family']]
        spec = QuerySpec(parse_scope(row['base']['scope']))
        query = spec.scope.concept
        index = RetrievalIndex(snapshot, config=CONFIG)
        locators = NavigationTools(index, spec, AgentLimits(), allow_unknown_entity=True).execute(Grep(query)).locations
        exact = [item for item in locators if item.scope == spec.scope]
        if len(exact) != 1 or len(locators) < 2:
            raise ValueError('Expected one exact and at least one distractor')
        left, right = exact[0].address, locators[-1].address
        def swap(address):
            return right if address == left else left if address == right else address
        moved = DocumentSnapshot(snapshot.document_id, tuple(replace(cell, address=swap(cell.address)) for cell in snapshot.cells))
        moved_index = RetrievalIndex(moved, config=CONFIG)
        moved_index._count_tokens = encoder.count_tokens
        base = copy.deepcopy(row['base'])
        for field in ('observed', 'citations'):
            base['packet'][field] = [asdict(swap(CellAddress(**a))) for a in base['packet'][field]]
        options = {name: run(moved, moved_index, base, query, name == 'scope') for name in ('first', 'scope')}
        shuffled.append({'family': row['family'], 'id': row['id'], 'old': asdict(left), 'new': asdict(right),
                         'snapshot_sha256': moved.sha256, 'variants': options, 'snapshot': moved})
    # Lot is part of the canonical section. An unrecognized lot exercises scope safety.
    from aegis.evidence import LookupScope, SourceCell, ValueKind
    from aegis.scope_resolution import ScopeResolver
    lot_scope = LookupScope('factory', 'drying interval', 'edition 1', 'lot 451', 'hours', ValueKind.VALUE)
    other_scope = replace(lot_scope, section='lot 452')
    lot_snapshot = DocumentSnapshot('lot-control', (
        SourceCell(CellAddress(1, 1, 1), '11', lot_scope),
        SourceCell(CellAddress(1, 8, 1), '16', other_scope)))
    lot_index = RetrievalIndex(lot_snapshot, config=CONFIG)
    lot_index._count_tokens = encoder.count_tokens
    lot_controls = []
    for requested in ('lot 451', 'lot 452', 'lot 999'):
        question = f'What is the drying interval for {requested} in edition 1 in hours?'
        resolved = ScopeResolver(lot_snapshot).resolve(question).spec.scope
        base = {'scope': asdict(resolved), 'missing': list(resolved.missing_fields()), 'outcome': 'clarify',
                'reason': 'ambiguous_query', 'gate': 'unknown', 'gate_reasons': ['ambiguous_query'],
                'observed_gate': 'unknown', 'observed_gate_reasons': ['ambiguous_query'], 'fact': None,
                'packet': {'observed': [], 'citations': [], 'token_exclusions': [], 'tokens': 0},
                'stages': {'hybrid': {'stop': 'complete'}}, 'elapsed_ms': 0.0}
        lot_controls.append({'question': question, 'scope': asdict(resolved),
                             'first': run(lot_snapshot, lot_index, base, 'drying interval', False),
                             'scope_ranked': run(lot_snapshot, lot_index, base, 'drying interval', True)})
    (args.out / 'replay.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in raw))
    gold_path = root / 'sealed-gold.json'
    if sha(gold_path) != freeze['sha256'][gold_path.name]:
        raise ValueError('Gold changed')
    gold = json.loads(gold_path.read_bytes())
    evaluated = []
    for row in raw:
        snapshot = snapshots[row['family']]
        label = gold[row['family']][row['id']]
        arms = {'hybrid': score(row['base'], label, snapshot),
                'api_live': score(row['api'], label, snapshot)}
        arms.update({name: score(row['variants'][name]['run'], label, snapshot) for name in ARMS})
        expected = {tuple(a) for a in label.get('citations', [])}
        diagnostics = {}
        for name, result in row['variants'].items():
            def coords(items):
                return {(a['page'], a['line'], a['column']) for a in items}
            diagnostics[name] = {'gold_located': bool(coords(result['candidates']) & expected),
                                 'gold_read': bool(coords(result['read']) & expected),
                                 'gold_packed': arms[name]['gold_cite_packed']}
        evaluated.append({'id': row['family'] + '/' + row['id'], 'tag': label['tag'],
                          'arms': arms, 'diagnostics': diagnostics})
    controls = []
    for item in shuffled:
        label = copy.deepcopy(gold[item['family']][item['id']])
        old, new = item['old'], item['new']
        old_tuple = (old['page'], old['line'], old['column'])
        new_tuple = (new['page'], new['line'], new['column'])
        label['citations'] = [list(new_tuple if tuple(a) == old_tuple else old_tuple if tuple(a) == new_tuple else tuple(a)) for a in label['citations']]
        results = {name: score(result['run'], label, item['snapshot']) for name, result in item['variants'].items()}
        controls.append({'id': item['family'] + '/' + item['id'], 'old': old, 'new': new,
                         'variants': item['variants'], 'scores': results})
    (args.out / 'controls.json').write_text(json.dumps({'reordered': controls, 'lots': lot_controls}, indent=2) + '\n')
    summary = {'input_sha256': sha(path), 'api_replay_sha256': sha(args.api_replay),
               'arms': {name: aggregate(evaluated, name) for name in ('hybrid', 'api_live', *ARMS)},
               'paired': {name: compare(evaluated, name) for name in ('api_live', *ARMS)}}
    (args.out / 'cases.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in evaluated))
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
