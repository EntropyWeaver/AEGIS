"""Replay frozen hybrid evidence while varying scope resolution only."""
import argparse
import copy
import gzip
import json
import re
from dataclasses import asdict, replace
from pathlib import Path

from aegis.evidence import CellAddress, QuerySpec, verify_lookup
from aegis.lookup import evaluate_lookup
from aegis.routing import Route
from aegis.scope_resolution import FieldResolution, ResolutionBasis, ScopeResolution, ScopeResolver, _normalize
from examples.evaluate_read_ablation5 import aggregate, compare, score
from examples.run_lookup import DEMO_BUDGET, DEMO_POLICY, FIXTURES
from examples.run_read_ablation5 import VETOES, sha
from examples.run_read_bank import frozen_bank, make_snapshot


class SectionResolver(ScopeResolver):
    """Keep the comma boundary in the specific 'table, how' construction."""
    def resolve(self, question):
        self._table_how = bool(re.search(r'\btable\s*,\s*how\b', question, re.I))
        return super().resolve(question)

    def _resolve_field(self, field, text, default=None):
        if field == 'section' and self._table_how:
            text = re.sub(r'\btable how\b', 'how', text)
        return super()._resolve_field(field, text, default)


class HeaderResolver(ScopeResolver):
    """Propose a unique concept when at least two header words occur in the query."""
    def __init__(self, snapshot):
        super().__init__(snapshot)
        self.concepts = sorted({cell.scope.concept for cell in snapshot.cells if cell.scope.concept})

    def resolve(self, question):
        baseline = super().resolve(question)
        current = next(field for field in baseline.fields if field.field == 'concept')
        if current.basis is not ResolutionBasis.MISSING:
            return baseline
        words = set(_normalize(question).split())
        generic = {'area', 'mileage', 'electricity', 'sales', 'road'}
        candidates = [concept for concept in self.concepts
                      if len((set(_normalize(concept).split()) - generic) & words) >= 2]
        if len(candidates) != 1:
            return baseline
        concept = candidates[0]
        rewritten = _normalize(question) + ' ' + _normalize(concept)
        proposal = super().resolve(rewritten)
        # Only the concept and its established unit/kind defaults may change.
        changed = {'concept', 'unit', 'value_kind'}
        fields = tuple(new if old.field in changed else old
                       for old, new in zip(baseline.fields, proposal.fields, strict=True))
        if next(item for item in fields if item.field == 'concept').value != concept:
            return baseline
        return ScopeResolution(QuerySpec(replace(baseline.spec.scope, **{
            field.field: field.value for field in fields if field.field in changed
        })), fields)


def infer(resolver, question, snapshot, baseline):
    resolution = resolver.resolve(question)
    observed = tuple(snapshot.cite(CellAddress(**a)) for a in baseline['packet']['observed'])
    citations = tuple(snapshot.cite(CellAddress(**a)) for a in baseline['packet']['citations'])
    gate = verify_lookup(resolution.spec, snapshot, observed)
    decision = evaluate_lookup(resolution.spec, snapshot, citations, DEMO_BUDGET, DEMO_POLICY)
    vetoes = VETOES.intersection(gate.reasons)
    outcome, reason, plan = 'abstain', decision.decision.reason, None
    if decision.decision.route is Route.CLARIFY:
        outcome = 'clarify'
    elif vetoes:
        reason = sorted(vetoes)[0]
    elif decision.decision.route is Route.GENERATE:
        outcome, plan = 'answer', decision.gate.plan
    result = copy.deepcopy(baseline)
    result.update(scope=asdict(resolution.spec.scope), missing=list(resolution.spec.scope.missing_fields()),
                  outcome=outcome, reason=reason, gate=decision.gate.status,
                  gate_reasons=list(decision.gate.reasons), observed_gate=gate.status,
                  observed_gate_reasons=list(gate.reasons),
                  fact={'value': str(plan.value), 'unit': plan.scope.unit,
                        'citations': [asdict(span) for span in plan.citations]} if plan else None)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--replay', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    root = FIXTURES / 'read-real'
    freeze, source, data = frozen_bank('real', root)
    replay_text = gzip.decompress(args.replay.read_bytes()).decode() if args.replay.suffix == '.gz' else args.replay.read_text()
    original = {(row['family'], row['id']): row for line in replay_text.splitlines()
                if (row := json.loads(line)).get('type') == 'case'}
    output, snapshots, controls = [], {}, []
    for doc in data['documents']:
        snapshot = make_snapshot(doc)
        snapshots[doc['family']] = snapshot
        resolvers = {'hybrid': ScopeResolver(snapshot), 'section': SectionResolver(snapshot),
                     'headers': HeaderResolver(snapshot)}
        for case in doc['cases']:
            frozen = original[(doc['family'], case['id'])]
            if frozen['snapshot_sha256'] != snapshot.sha256:
                raise ValueError('Snapshot mismatch')
            base = frozen['arms']['hybrid']
            arms = {name: infer(resolver, case['text'], snapshot, base)
                    for name, resolver in resolvers.items()}
            fields = ('scope', 'missing', 'outcome', 'reason', 'fact', 'gate', 'gate_reasons')
            if any(arms['hybrid'][name] != base[name] for name in fields):
                raise ValueError(f'Baseline differs: {doc["family"]}/{case["id"]}: ' + repr([(name, arms['hybrid'][name], base[name]) for name in fields if arms['hybrid'][name] != base[name]]))
            output.append({'family': doc['family'], 'id': case['id'], 'question': case['text'],
                           'snapshot_sha256': snapshot.sha256, 'arms': arms})
        sample = next(case for case in doc['cases'] if 'table, how' in case['text']) if any(
            'table, how' in case['text'] for case in doc['cases']) else doc['cases'][0]
        for suffix, text in [('unknown', sample['text'] + ' Use table nonexistent.'),
                             ('conflict', sample['text'] + ' Use section nonexistent.')]:
            fields = {name: asdict(resolver.resolve(text).spec.scope) for name, resolver in resolvers.items()}
            controls.append({'id': doc['family'] + '/' + suffix, 'question': text, 'scopes': fields})
    # Diagnostic counterfactuals reuse the base packet to isolate interpretation.
    misleading = [
        ('census-area', 'sample-02', 'I need the 2010 figure for the amount of coastal water pollution in Connecticut. Can you give it in square miles?'),
        ('fhwa-road-length', 'sample-12', 'I need the 2023 figure for the Interstate construction network in rural areas in Texas. Can you give it in miles?'),
        ('eia-electricity-sales', 'sample-04', 'How much electricity sold to hospital customers across all sectors in Hawaii in 2024? Give it in thousand megawatt hours.'),
    ]
    for family, case_id, question in misleading:
        snapshot = snapshots[family]
        baseline = original[(family, case_id)]['arms']['hybrid']
        result = infer(HeaderResolver(snapshot), question, snapshot, baseline)
        controls.append({'id': family + '/misleading', 'question': question,
                         'packet_from': case_id, 'expected': 'clarify', 'result': result})
    (args.out / 'replay.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in output))
    (args.out / 'controls.json').write_text(json.dumps(controls, indent=2) + '\n')
    gold_path = root / 'real-gold.json'
    if sha(gold_path) != freeze['sha256'][gold_path.name]:
        raise ValueError('Gold changed')
    gold = json.loads(gold_path.read_bytes())
    rows = []
    for row in output:
        label = gold[row['family']][row['id']]
        rows.append({'id': row['family'] + '/' + row['id'], 'tag': label['tag'],
                     'arms': {name: score(arm, label, snapshots[row['family']])
                              for name, arm in row['arms'].items()}})
    summary = {'input_sha256': sha(source), 'frozen_replay_sha256': sha(args.replay),
               'arms': {name: aggregate(rows, name) for name in ('hybrid', 'section', 'headers')},
               'paired': {name: compare(rows, name) for name in ('section', 'headers')},
               'controls': controls}
    (args.out / 'cases.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in rows))
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
