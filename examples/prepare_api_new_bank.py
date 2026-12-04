"""Freeze two documented numeric-table families and separate stress mutations."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent / 'fixtures' / 'read-api-new'
# Values are transcribed from the summary-statistics tables in the frozen sources.
TABLES = {
    'iris-statistics': {
        'source': 'iris-source.rst', 'entity': 'iris plants', 'unit': 'cm',
        'metrics': {
            'sepal length': ['4.3', '7.9', '5.84', '0.83'],
            'sepal width': ['2.0', '4.4', '3.05', '0.43'],
            'petal length': ['1.0', '6.9', '3.76', '1.76'],
            'petal width': ['0.1', '2.5', '1.20', '0.76'],
        },
    },
    'wine-statistics': {
        'source': 'wine-source.rst', 'entity': 'wine analysis', 'unit': 'reported units',
        'metrics': {
            'alcohol': ['11.0', '14.8', '13.0', '0.8'],
            'malic acid': ['0.74', '5.80', '2.34', '1.12'],
            'magnesium': ['70.0', '162.0', '99.7', '14.3'],
            'proline': ['278', '1680', '746', '315'],
        },
    },
}
SECTIONS = ('minimum', 'maximum', 'mean', 'standard deviation')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    all_docs, all_gold = {}, {}
    for subset in ('natural', 'stress'):
        documents, gold = [], {}
        for family, spec in TABLES.items():
            source = ROOT / spec['source']
            lines = source.read_text().splitlines()
            for metric, values in spec['metrics'].items():
                found = [line for line in lines if line.lower().startswith(metric + ':')]
                if len(found) != 1 or found[0].split(':', 1)[1].split()[:4] != values:
                    raise ValueError(f'Source transcription mismatch: {family}/{metric}')
            cells, cases, labels = [], [], {}
            for row, (metric, values) in enumerate(spec['metrics'].items(), 1):
                for column, (section, value) in enumerate(zip(SECTIONS, values, strict=True), 1):
                    scope = {'entity': spec['entity'], 'concept': metric, 'period': 'dataset summary',
                             'section': section, 'unit': spec['unit'], 'value_kind': 'value'}
                    cells.append({'address': [1, row, column], 'text': value, 'scope': scope})
                    if subset == 'natural' and column in (1, 3):
                        case_id = f'{metric.replace(" ", "-")}-{section}'
                        cases.append({'id': case_id, 'text': f'What is the {section} {metric} in {spec["unit"]}?'})
                        labels[case_id] = {'tag': 'document-table', 'outcome': 'answer', 'scope': scope,
                                           'value': value, 'unit': spec['unit'], 'tolerance': '0',
                                           'citations': [[1, row, column]]}
            if subset == 'stress':
                metrics = list(spec['metrics'])
                for number, metric in enumerate(metrics[:2], 1):
                    cell = next(x for x in cells if x['scope']['concept'] == metric and x['scope']['section'] == 'mean')
                    case_id = f'cross-reference-{number}'
                    cases.append({'id': case_id, 'text': f'For worksheet batch {700 + number}, what is the mean {metric} in {spec["unit"]}?'})
                    labels[case_id] = {'tag': 'cross-reference-mutation', 'outcome': 'answer', 'scope': cell['scope'],
                                       'value': cell['text'], 'unit': spec['unit'], 'tolerance': '0', 'citations': [cell['address']]}
                    for d in range(12):
                        fake_scope = cell['scope'] | {'section': f'mean worksheet batch {700 + number} series {d + 1}'}
                        cells.append({'address': [2 + number, 30 + d, 1], 'text': str(700 + number), 'scope': fake_scope})
                for tag, metric in [('conflict', metrics[2]), ('partial', metrics[3])]:
                    cell = next(x for x in cells if x['scope']['concept'] == metric and x['scope']['section'] == 'mean')
                    rival_scope = cell['scope'].copy()
                    if tag == 'partial':
                        rival_scope['section'] = None
                    cells.append({'address': [8, 10 if tag == 'conflict' else 20, 1],
                                  'text': str(float(cell['text']) + 1), 'scope': rival_scope})
                    cases.append({'id': tag, 'text': f'What is the mean {metric} in {spec["unit"]}?'})
                    labels[tag] = {'tag': tag + '-mutation', 'outcome': 'abstain', 'scope': cell['scope']}
            doc_family = family + ('-stress' if subset == 'stress' else '')
            documents.append({'family': doc_family, 'document_id': doc_family,
                              'source': {'path': spec['source'], 'sha256': digest(source),
                                         'provenance': 'published summary table; stress cells are synthetic' if subset == 'stress' else 'published summary table'},
                              'cells': cells, 'cases': cases})
            gold[doc_family] = labels
        data = {'schema': 'aegis-read-bank-v1', 'split': subset, 'documents': documents}
        (ROOT / f'{subset}.json').write_text(json.dumps(data, indent=2) + '\n')
        (ROOT / f'{subset}-gold.json').write_text(json.dumps(gold, indent=2) + '\n')
        all_docs[subset] = [d['family'] for d in documents]
        all_gold[subset] = len([case for d in documents for case in d['cases']])
    names = [f'{s}{suffix}' for s in ('natural', 'stress') for suffix in ('.json', '-gold.json')]
    names += ['iris-source.rst', 'wine-source.rst']
    manifest = {'schema': 'aegis-read-bank-freeze-v1', 'families': all_docs, 'counts': all_gold,
                'sampling': 'all four chosen metrics with minimum and mean; 8 authored questions per document',
                'sha256': {name: digest(ROOT / name) for name in names}}
    (ROOT / 'freeze.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
