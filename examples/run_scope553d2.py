"""Check requested concept before verifying the frozen D.1 proposal."""

import argparse
import json
import re
from dataclasses import replace
from pathlib import Path

from aegis.evidence import DocumentSnapshot, LookupScope
from aegis.scope_resolution import _normalize
from examples.run_scope54 import SCOPE54
from examples.run_scope553d1 import ConceptCandidate, IntentCheck, _terms, replay


EXPERIMENT = "aegis-frozen-concept-intent-v1"
_SECTION = re.compile(r"(?:\([a-z0-9]+\)\s*){2,}", re.I)
_EXCLUSION = re.compile(r"\b(?:not|except|excluding|without|rather than|other than|instead of|versus|vs)\b")


def _mentioned(label: str, normalized_question: str) -> bool:
    return f" {_normalize(label)} " in f" {normalized_question} "


def _qualified_phrases(normalized_question: str, proposal: str) -> dict[str, int]:
    """Capture bounded noun phrases with an explicit extra or different modifier."""
    words = proposal.split()
    phrases: dict[str, int] = {}
    for start in range(len(words) - 1):
        suffix = " ".join(words[start:])
        pattern = (
            rf"\b(?:the|a|an) ([a-z]+(?: [a-z]+){{0,2}}) {re.escape(suffix)}"
            r"(?= (?:in|at|under|from|of|for)\b|$)"
        )
        for prefix in re.findall(pattern, normalized_question):
            phrase = f"{prefix} {suffix}"
            word_count = len(prefix.split())
            if len(_terms(prefix)) == word_count and not _mentioned(phrase, proposal):
                phrases.setdefault(phrase, word_count)
    return phrases


def check_intent(
    question: str, scope: LookupScope, snapshot: DocumentSnapshot,
    candidates: tuple[ConceptCandidate, ...], proposal: str,
) -> IntentCheck:
    normalized = _normalize(question)
    if _EXCLUSION.search(normalized):
        return IntentCheck("clarify", "exclusion_or_comparison")

    sections = {_normalize(match) for match in _SECTION.findall(question)}
    if sections and sections != {_normalize(scope.section or "")}:
        return IntentCheck("clarify", "conflicting_section_reference")

    catalog = {cell.scope.concept for cell in snapshot.cells
               if cell.scope.concept and replace(cell.scope, concept=None) == scope}
    labels = {label for label in catalog if _mentioned(label, normalized)}
    # For overlapping labels, retain the most specific literal mention.
    labels = {label for label in labels if not any(
        label != other and _normalize(label) != _normalize(other) and _mentioned(label, _normalize(other))
        for other in labels
    )}
    if len(labels) > 1:
        return IntentCheck("clarify", "multiple_literal_concepts")
    packet_labels = {candidate.concept for candidate in candidates}
    if labels and labels != {proposal}:
        requested = labels.pop()
        if requested not in packet_labels:
            return IntentCheck("abstain", "requested_concept_missing_from_packet", requested)
        return IntentCheck("clarify", "proposal_conflicts_with_requested_concept", requested)

    normalized_proposal = _normalize(proposal)
    phrases = _qualified_phrases(normalized, normalized_proposal)
    if len(phrases) == 1:
        (requested, modifier_words), = phrases.items()
        if modifier_words >= 2 and requested not in {_normalize(label) for label in packet_labels}:
            return IntentCheck("abstain", "explicit_phrase_missing_from_packet", requested)
        return IntentCheck("clarify", "unconfirmed_qualifier", requested)
    if phrases:
        return IntentCheck("clarify", "multiple_qualified_phrases")
    if labels == {proposal}:
        return IntentCheck("supported", "literal_concept", proposal)
    if sections and {cell.scope.concept for cell in snapshot.cells if cell.scope.section == scope.section} == {proposal}:
        return IntentCheck("supported", "explicit_unique_section", proposal)
    return IntentCheck("clarify", "distinguishing_terms_unconfirmed")


def replay_intent(raw_trace: bytes, corpus_path: Path):
    for row in replay(raw_trace, corpus_path, intent_guard=check_intent):
        if row["type"] == "collection":
            row = row | {"schema": EXPERIMENT}
        yield row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("retrieval_trace", type=Path)
    parser.add_argument("--corpus", type=Path, default=SCOPE54 / "manifest.json")
    args = parser.parse_args()
    for row in replay_intent(args.retrieval_trace.read_bytes(), args.corpus):
        print(json.dumps(row))


if __name__ == "__main__":
    main()
