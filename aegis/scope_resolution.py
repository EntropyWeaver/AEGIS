"""Resolve a single numeric lookup from explicit labels and document context."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, fields
from enum import StrEnum

from aegis.evidence import DocumentSnapshot, LookupScope, QuerySpec, ValueKind


class ResolutionBasis(StrEnum):
    MENTION = "mention"
    DOCUMENT_CONTEXT = "document_context"
    AMBIGUOUS = "ambiguous"
    UNRECOGNIZED = "unrecognized"
    MISSING = "missing"
    UNSUPPORTED_EXPRESSION = "unsupported_expression"


@dataclass(frozen=True)
class FieldResolution:
    field: str
    basis: ResolutionBasis
    value: str | None = None
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScopeResolution:
    spec: QuerySpec
    fields: tuple[FieldResolution, ...]


_FIELDS = tuple(field.name for field in fields(LookupScope))
_WORDS = re.compile(r"[^\W_]+")
_UNSUPPORTED_EXPRESSION = re.compile(
    r"\b(?:versus|vs|or|both|either|respectively|compare|difference between|sum of|"
    r"compared (?:to|with)|rather than|instead of|except|excluding|other than|"
    r"but not|not the|not including|not specified|unspecified|without specifying|"
    r"without (?:a|an|the|any)|not (?:edition|revision|(?:19|20|21)[0-9]{2})|"
    r"(?:edition|rev|revision|version) \w+ (?:and|to) \w+)\b"
)
_QUALIFIERS = {
    "entity": re.compile(r"\b(?:entity|facility|site|organization) \w+\b"),
    "period": re.compile(
        r"\b(?:(?:edition|version|rev|revision) \w+|(?:19|20|21)[0-9]{2}|q[1-4]|"
        r"calendar year|fiscal year|latest|this quarter|last year|previous (?:edition|revision|quarter))\b"
    ),
    "section": re.compile(
        r"\b(?:(?:section|table|annex|appendix) \w+|\w+ (?:dome|tier|wing|floor)|"
        r"[1-5]xx|tcp|udp|sctp|dccp)\b"
    ),
    "unit": re.compile(r"\b(?:(?:expressed|measured|given|reported) in|units? of) (\w+)\b"),
}
_UNIT_ALIASES = {
    "usd": ("us dollar", "us dollars", "dollar", "dollars"),
    "seconds": ("s", "second", "seconds", "sec", "secs"),
    "milliseconds": ("millisecond", "milliseconds", "ms", "msec"),
    "minutes": ("minute", "minutes", "min", "mins"),
    "hours": ("hour", "hours", "hr", "hrs"),
    "days": ("day", "days"),
    "weeks": ("week", "weeks"),
    "months": ("month", "months"),
    "years": ("year", "years"),
    "mm": ("millimeter", "millimeters", "millimetre", "millimetres"),
    "cm": ("centimeter", "centimeters", "centimetre", "centimetres"),
    "m": ("meter", "meters", "metre", "metres"),
    "km": ("kilometer", "kilometers", "kilometre", "kilometres"),
    "inches": ("inch", "inches"),
    "feet": ("foot", "feet"),
    "miles": ("mile", "miles"),
    "fortnights": ("fortnight", "fortnights"),
    "kg": ("kilogram", "kilograms"),
    "kg/m^3": ("kg per cubic metre", "kg per cubic meter", "kilograms per cubic metre"),
    "bytes": ("byte", "bytes"),
    "percent": ("percent", "percentage"),
}
_KIND_ALIASES = {ValueKind.TOTAL: ("total", "grand total"), ValueKind.SUBTOTAL: ("subtotal", "sub total")}
_SERVICE_PREFIX = re.compile(r"\b(?:service|assigned to|for) (?:the )?$")
_SERVICE_SUFFIX = re.compile(r"^ (?:service|registry entry)\b")
_SERVICE_MODIFIER = re.compile(r"\b(?:encrypted|secure|tls|ssl)\b")


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold().replace("%", " percent ").replace("$", " usd ")
    return " ".join(_WORDS.findall(text))


def _expressions(field: str, labels: set[str]) -> dict[str, set[str]]:
    expressions: dict[str, set[str]] = defaultdict(set)
    for label in labels:
        expressions[_normalize(label)].add(label)
    if field == "unit":
        for unit, aliases in _UNIT_ALIASES.items():
            phrases = {_normalize(phrase) for phrase in (unit, *aliases)}
            canonical = {label for label in labels if _normalize(label) in phrases} or {unit}
            for phrase in phrases:
                expressions[phrase].update(canonical)
    elif field == "value_kind":
        for kind, aliases in _KIND_ALIASES.items():
            for alias in aliases:
                expressions[alias].add(kind)
    return expressions


class ScopeResolver:
    """Interpret labels independently of which combinations have data."""

    version = "literal-scope-v2"

    def __init__(self, snapshot: DocumentSnapshot) -> None:
        self.snapshot_sha256 = snapshot.sha256
        self._port_registry = bool(snapshot.cells) and all(cell.scope.unit == "port" for cell in snapshot.cells)
        self._defaults: dict[str, str] = {}
        self._patterns: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = {}
        # Unit and value kind can be part of the definition of a metric. Derive
        # them across all of its rows, independently of place, period or value.
        by_concept: dict[str, dict[str, set[str | None]]] = {}
        for cell in snapshot.cells:
            concept = cell.scope.concept
            if concept is not None:
                dimensions = by_concept.setdefault(concept, {"unit": set(), "value_kind": set()})
                for field, values in dimensions.items():
                    values.add(getattr(cell.scope, field))
        self._concept_defaults = {
            concept: {field: next(iter(values)) for field, values in dimensions.items()
                      if len(values) == 1 and None not in values}
            for concept, dimensions in by_concept.items()
        }
        for field in _FIELDS:
            labels = {getattr(cell.scope, field) for cell in snapshot.cells}
            if field != "concept" and len(labels) == 1 and None not in labels:
                self._defaults[field] = next(iter(labels))
            labels.discard(None)
            expressions = _expressions(field, labels)
            self._patterns[field] = tuple(
                (re.compile(rf"(?<!\S){re.escape(phrase)}(?!\S)"), label)
                # Single-letter tokens also occur as articles and in possessives.
                for phrase, values in sorted(expressions.items()) if len(phrase) >= 2
                for label in sorted(values)
            )

    def resolve(self, question: str) -> ScopeResolution:
        text = _normalize(question)
        if _UNSUPPORTED_EXPRESSION.search(text):
            decisions = tuple(FieldResolution(field, ResolutionBasis.UNSUPPORTED_EXPRESSION) for field in _FIELDS)
        else:
            concept = self._resolve_field("concept", text)
            defaults = self._concept_defaults.get(concept.value, {})
            decisions = tuple(
                concept if field == "concept" else self._resolve_field(field, text, defaults.get(field))
                for field in _FIELDS
            )
        values = {decision.field: decision.value for decision in decisions}
        if values["value_kind"] is not None:
            values["value_kind"] = ValueKind(values["value_kind"])
        return ScopeResolution(QuerySpec(LookupScope(**values)), decisions)

    def _resolve_field(self, field: str, text: str, default: str | None = None) -> FieldResolution:
        hits = sorted(
            (hit.start(), hit.end(), label)
            for pattern, label in self._patterns[field] for hit in pattern.finditer(text)
        )
        mentions = tuple(
            (start, end, label) for start, end, label in hits
            if not any(left <= start and end <= right and (left, right) != (start, end)
                       for left, right, _ in hits)
        )
        candidates = tuple(sorted({label for _, _, label in mentions}))
        if field == "concept" and self._port_registry and mentions:
            anchored = tuple(sorted({
                label for start, end, label in mentions
                if _SERVICE_PREFIX.search(text[:start]) or _SERVICE_SUFFIX.match(text[end:])
            }))
            if not anchored or _SERVICE_MODIFIER.search(text):
                return FieldResolution(field, ResolutionBasis.UNRECOGNIZED, candidates=candidates)
            candidates = anchored
        qualifier = _QUALIFIERS.get(field)
        if qualifier and any(
            not any(hit.start() < end and start < hit.end()
                    for start, end, _ in mentions)
            for hit in qualifier.finditer(text)
        ):
            return FieldResolution(field, ResolutionBasis.UNRECOGNIZED, candidates=candidates)
        if len(candidates) == 1:
            return FieldResolution(field, ResolutionBasis.MENTION, candidates[0], candidates)
        if candidates:
            return FieldResolution(field, ResolutionBasis.AMBIGUOUS, candidates=candidates)
        default = default or self._defaults.get(field)
        if default is not None:
            return FieldResolution(field, ResolutionBasis.DOCUMENT_CONTEXT, default, (default,))
        return FieldResolution(field, ResolutionBasis.MISSING)
