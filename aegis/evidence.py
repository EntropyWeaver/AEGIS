"""Verify a direct lookup against a snapshot of structured document cells."""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping


class ValueKind(StrEnum):
    TOTAL = "total"
    SUBTOTAL = "subtotal"
    VALUE = "value"


@dataclass(frozen=True, order=True)
class CellAddress:
    """One-based page, line and column in the canonical document."""

    page: int
    line: int
    column: int

    def __post_init__(self) -> None:
        if min(self.page, self.line, self.column) < 1:
            raise ValueError("Cell coordinates must start at 1")


@dataclass(frozen=True)
class LookupScope:
    """Canonical labels resolved from a query or from document structure."""

    entity: str | None
    concept: str | None
    period: str | None
    section: str | None
    unit: str | None
    value_kind: ValueKind | None

    def __post_init__(self) -> None:
        for name in ("entity", "concept", "period", "section", "unit"):
            value = getattr(self, name)
            if value is not None and (not value or value != value.strip()):
                raise ValueError(f"{name} must be a canonical label or None")

    def missing_fields(self) -> tuple[str, ...]:
        return tuple(name for name, value in asdict(self).items() if value is None)


@dataclass(frozen=True)
class QuerySpec:
    scope: LookupScope


@dataclass(frozen=True)
class SourceCell:
    """Source text and context supplied by the trusted document conversion."""

    address: CellAddress
    text: str
    scope: LookupScope


@dataclass(frozen=True)
class EvidenceSpan:
    document_id: str
    snapshot_sha256: str
    address: CellAddress
    text: str


@dataclass(frozen=True)
class DocumentSnapshot:
    """Content-addressed snapshot of a prestructured document conversion."""

    document_id: str
    cells: tuple[SourceCell, ...]
    sha256: str = field(init=False)
    _index: Mapping[CellAddress, SourceCell] = field(
        init=False, repr=False, compare=False,
    )

    def __post_init__(self) -> None:
        ordered = tuple(sorted(self.cells, key=lambda cell: cell.address))
        index = {cell.address: cell for cell in ordered}
        if len(index) != len(ordered):
            raise ValueError("Duplicate cell coordinates in document snapshot")
        payload = json.dumps(
            {"document_id": self.document_id, "cells": [asdict(c) for c in ordered]},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        object.__setattr__(self, "cells", ordered)
        object.__setattr__(self, "_index", MappingProxyType(index))
        object.__setattr__(self, "sha256", hashlib.sha256(payload.encode()).hexdigest())

    def cite(self, address: CellAddress) -> EvidenceSpan:
        cell = self._index[address]
        return EvidenceSpan(self.document_id, self.sha256, address, cell.text)

    def resolve(self, span: EvidenceSpan) -> SourceCell | None:
        if span.document_id != self.document_id or span.snapshot_sha256 != self.sha256:
            return None
        cell = self._index.get(span.address)
        if cell is None or cell.text != span.text:
            return None
        return cell


class GateStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


class EvidenceReason(StrEnum):
    SUPPORTED = "supported"
    AMBIGUOUS_QUERY = "ambiguous_query"
    INVALID_PROVENANCE = "invalid_provenance"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    WRONG_SCOPE = "wrong_scope"
    WRONG_VALUE_KIND = "wrong_value_kind"
    WRONG_UNIT = "wrong_unit"
    STRUCTURE_UNKNOWN = "structure_unknown"
    UNIT_UNKNOWN = "unit_unknown"
    UNSUPPORTED_NUMBER_FORMAT = "unsupported_number_format"
    CONFLICTING_EVIDENCE = "conflicting_evidence"


@dataclass(frozen=True)
class EvidencePlan:
    value: Decimal
    scope: LookupScope
    citations: tuple[EvidenceSpan, ...]


@dataclass(frozen=True)
class GateResult:
    status: GateStatus
    reasons: tuple[EvidenceReason, ...]
    plan: EvidencePlan | None = None

    def __post_init__(self) -> None:
        if not self.reasons:
            raise ValueError("Every gate result requires a reason")
        if (self.status is GateStatus.PASS) != (self.plan is not None):
            raise ValueError("Only PASS results carry an evidence plan")


_CANONICAL_NUMBER = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
_UNKNOWN_REASONS = frozenset({
    EvidenceReason.STRUCTURE_UNKNOWN,
    EvidenceReason.UNIT_UNKNOWN,
    EvidenceReason.UNSUPPORTED_NUMBER_FORMAT,
})


def _check_cell(requested: LookupScope, cell: SourceCell) -> EvidenceReason:
    actual = cell.scope
    scope_fields = ("entity", "concept", "period", "section")
    for name in scope_fields:
        value = getattr(actual, name)
        if value is not None and value != getattr(requested, name):
            return EvidenceReason.WRONG_SCOPE
    if actual.value_kind is not None and actual.value_kind != requested.value_kind:
        return EvidenceReason.WRONG_VALUE_KIND
    if actual.unit is not None and actual.unit != requested.unit:
        return EvidenceReason.WRONG_UNIT
    if actual.value_kind is None or any(
        getattr(actual, name) is None for name in scope_fields
    ):
        return EvidenceReason.STRUCTURE_UNKNOWN
    if actual.unit is None:
        return EvidenceReason.UNIT_UNKNOWN
    if _CANONICAL_NUMBER.fullmatch(cell.text) is None:
        return EvidenceReason.UNSUPPORTED_NUMBER_FORMAT
    return EvidenceReason.SUPPORTED


def verify_lookup(
    spec: QuerySpec,
    snapshot: DocumentSnapshot,
    spans: Sequence[EvidenceSpan],
) -> GateResult:
    """Verify only the retrieved cells, using the snapshot to resolve citations."""
    if spec.scope.missing_fields():
        return GateResult(GateStatus.UNKNOWN, (EvidenceReason.AMBIGUOUS_QUERY,))
    if not spans:
        return GateResult(GateStatus.UNKNOWN, (EvidenceReason.INSUFFICIENT_EVIDENCE,))

    support: dict[Decimal, list[EvidenceSpan]] = {}
    issues: set[EvidenceReason] = set()
    for span in sorted(set(spans), key=lambda item: item.address):
        cell = snapshot.resolve(span)
        if cell is None:
            return GateResult(GateStatus.FAIL, (EvidenceReason.INVALID_PROVENANCE,))
        reason = _check_cell(spec.scope, cell)
        if reason is EvidenceReason.SUPPORTED:
            support.setdefault(Decimal(cell.text), []).append(span)
        else:
            issues.add(reason)

    if len(support) > 1:
        return GateResult(GateStatus.FAIL, (EvidenceReason.CONFLICTING_EVIDENCE,))

    # A possibly matching value with unresolved context can hide a contradiction.
    if issues & _UNKNOWN_REASONS:
        return GateResult(GateStatus.UNKNOWN, tuple(sorted(issues)))
    if support:
        value, citations = next(iter(support.items()))
        plan = EvidencePlan(value, spec.scope, tuple(citations))
        return GateResult(GateStatus.PASS, (EvidenceReason.SUPPORTED,), plan)
    return GateResult(GateStatus.FAIL, tuple(sorted(issues)))
