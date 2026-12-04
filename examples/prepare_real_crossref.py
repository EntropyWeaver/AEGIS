"""Freeze manually curated two-hop real-source probes and missing-link controls."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent / 'fixtures' / 'real-crossref'
# Each cell is an exact text span, mapped to the source passages listed below.
DOCUMENTS = {
    'quic-rfc9000': {
        'entity': 'quic', 'period': 'rfc 9000', 'section': 'encoding', 'unit': 'bytes',
        'link': 'Packet number encoding at a sender and decoding at a receiver are described in Section 17.1.',
        'link_source': 'https://www.rfc-editor.org/rfc/rfc9000.html#section-12.3',
        'target_source': 'https://www.rfc-editor.org/rfc/rfc9000.html#section-17.1',
        'target_context': 'When present in long or short packet headers, they are encoded in 1 to 4 bytes.',
        'cases': [('maximum', 'maximum packet number length', '4'), ('minimum', 'minimum packet number length', '1')],
    },
    'mdn-wcag-contrast': {
        'entity': 'color contrast', 'period': 'wcag 2.2', 'section': 'definition', 'unit': 'ratio',
        'link': 'The [color contrast](https://w3c.github.io/wcag/guidelines/22/#dfn-contrast-ratio)',
        'link_source': 'https://github.com/mdn/content/blob/984f72a0a11fea5595e1fbecc5de2d7f4b2628f5/files/en-us/web/accessibility/guides/understanding_wcag/perceivable/color_contrast/index.md',
        'target_source': 'https://w3c.github.io/wcag/guidelines/22/#dfn-contrast-ratio',
        'target_context': '(L1 + 0.05) / (L2 + 0.05)',
        'cases': [('numerator', 'contrast numerator offset', '0.05'), ('denominator', 'contrast denominator offset', '0.05')],
    },
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    family_map = {}
    for subset in ('natural', 'stress'):
        documents, labels = [], {}
        for family, spec in DOCUMENTS.items():
            doc_family = family + ('-missing-link' if subset == 'stress' else '')
            link_scope = {'entity': spec['entity'], 'concept': 'source reference', 'period': spec['period'],
                          'section': 'references', 'unit': 'reference marker', 'value_kind': 'value'}
            cells = [] if subset == 'stress' else [{'address': [1, 1, 1], 'text': spec['link'], 'scope': link_scope}]
            cases, gold = [], {}
            for i, (name, concept, value) in enumerate(spec['cases'], 1):
                if value not in spec['target_context']:
                    raise ValueError(f'Numeric span absent from source: {family}/{name}')
                scope = {'entity': spec['entity'], 'concept': concept, 'period': spec['period'],
                         'section': spec['section'], 'unit': spec['unit'], 'value_kind': 'value'}
                address = [2, i, 1]
                cells.append({'address': address, 'text': value, 'scope': scope})
                cases.append({'id': name, 'text': f'Following the cited link, for {spec["section"]}, what is the {concept} in {spec["unit"]}?'})
                gold[name] = {'tag': 'missing-reference' if subset == 'stress' else 'genuine-reference',
                              'outcome': 'abstain' if subset == 'stress' else 'answer', 'scope': scope,
                              'value': value, 'unit': spec['unit'], 'tolerance': '0', 'citations': [address],
                              'link_citation': [1, 1, 1], 'target_citation': address}
            documents.append({'family': doc_family, 'document_id': doc_family,
                              'source': {'link_url': spec['link_source'], 'target_url': spec['target_source'],
                                         'link_excerpt': spec['link'], 'target_excerpt': spec['target_context'],
                                         'extraction': 'manually selected spans; labels and bundle assigned for experiment',
                                         'mutation': 'link span removed' if subset == 'stress' else None},
                              'cells': cells, 'cases': cases})
            labels[doc_family] = gold
        (ROOT / f'{subset}.json').write_text(json.dumps({'schema': 'aegis-read-bank-v1', 'split': subset,
                                                        'documents': documents}, indent=2) + '\n')
        (ROOT / f'{subset}-gold.json').write_text(json.dumps(labels, indent=2) + '\n')
        family_map[subset] = [doc['family'] for doc in documents]
    names = [f'{subset}{suffix}' for subset in ('natural', 'stress') for suffix in ('.json', '-gold.json')]
    (ROOT / 'freeze.json').write_text(json.dumps({'schema': 'aegis-read-bank-freeze-v1', 'families': family_map,
                                                  'sha256': {name: digest(ROOT / name) for name in names}}, indent=2) + '\n')


if __name__ == '__main__':
    main()
