"""Rank canonical document cells and pack citations for the lookup verifier."""

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from math import isfinite, log1p, sqrt, sumprod
from time import perf_counter_ns
from typing import Protocol

from aegis.evidence import CellAddress, DocumentSnapshot, EvidenceSpan, LookupScope, QuerySpec, SourceCell
from aegis.lookup import LookupResult, evaluate_lookup
from aegis.routing import Resources, RoutingPolicy


class SearchMode(StrEnum):
    BM25 = "bm25"
    BGE = "bge"
    HYBRID = "hybrid"


class Encoder(Protocol):
    max_tokens: int
    tokenizer_id: str

    def count_tokens(self, text: str) -> int: ...
    def encode_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...
    def encode_query(self, text: str) -> Sequence[float]: ...


@dataclass(frozen=True)
class SearchConfig:
    candidate_k: int = 40
    seed_k: int = 8
    rrf_k: int = 60
    packet_tokens: int = 768

    def __post_init__(self) -> None:
        if not 1 <= self.seed_k <= self.candidate_k:
            raise ValueError("Expected 1 <= seed_k <= candidate_k")
        if self.rrf_k < 1 or self.packet_tokens < 1:
            raise ValueError("RRF constant and packet budget must be positive")


@dataclass(frozen=True)
class Fragment:
    address: CellAddress
    entity: str | None
    text: str


@dataclass(frozen=True)
class RankedCell:
    address: CellAddress
    score: float


@dataclass(frozen=True)
class FusedCell(RankedCell):
    bm25_rank: int | None
    bge_rank: int | None


@dataclass(frozen=True)
class SkippedCell:
    address: CellAddress
    tokens: int


@dataclass(frozen=True)
class SearchTrace:
    bm25: tuple[RankedCell, ...] = ()
    bge: tuple[RankedCell, ...] = ()
    fused: tuple[FusedCell, ...] = ()
    seeds: tuple[CellAddress, ...] = ()
    citations: tuple[EvidenceSpan, ...] = ()
    dense_exclusions: tuple[SkippedCell, ...] = ()
    packet_exclusions: tuple[SkippedCell, ...] = ()
    packet_tokens: int = 0
    bm25_ms: float | None = None
    bge_ms: float | None = None
    fusion_ms: float | None = None
    packing_ms: float | None = None
    retrieval_ms: float = 0.0


class ScopePacketStatus(StrEnum):
    PACKED = "packed"
    EMPTY = "empty"
    ABSENT_FROM_SNAPSHOT = "absent_from_snapshot"
    PACKET_LIMIT = "scope_packet_limit"


@dataclass(frozen=True)
class ScopePacket:
    status: ScopePacketStatus
    candidates: int
    citations: tuple[EvidenceSpan, ...] = ()
    packet_tokens: int = 0


class ScopeCatalog:
    """Find all exact and partially labelled matches in a canonical snapshot."""

    def __init__(self, snapshot: DocumentSnapshot, *, complete: bool = False) -> None:
        self.snapshot = snapshot
        self.complete = complete
        self._exact: dict[LookupScope, list[CellAddress]] = defaultdict(list)
        self._partial: dict[tuple[tuple[str, str], ...], list[CellAddress]] = defaultdict(list)
        names = tuple(field.name for field in fields(LookupScope))
        for cell in snapshot.cells:
            labels = tuple((name, value) for name in names if (value := getattr(cell.scope, name)) is not None)
            if len(labels) == len(names):
                self._exact[cell.scope].append(cell.address)
            else:
                self._partial[labels].append(cell.address)

    def candidates(self, scope: LookupScope) -> tuple[CellAddress, ...]:
        if scope.missing_fields():
            raise ValueError("A scope lookup requires all query fields")
        addresses = list(self._exact.get(scope, ()))
        for labels, cells in self._partial.items():
            if all(getattr(scope, name) == value for name, value in labels):
                addresses.extend(cells)
        return tuple(sorted(addresses))


def render_fragment(cell: SourceCell) -> Fragment:
    scope = cell.scope
    fields = (
        ("Entity", scope.entity), ("Section", scope.section), ("Concept", scope.concept),
        ("Period", scope.period), ("Kind", scope.value_kind), ("Unit", scope.unit),
    )
    labels = [f"{name}: {value}" for name, value in fields if value is not None]
    return Fragment(cell.address, scope.entity, " | ".join([*labels, f"Amount: {cell.text}"]))


_TOKEN = re.compile(r"[^\W_]+(?:[.\-][^\W_]+)*")
_HYPHENS = str.maketrans("‐‑–—−", "-----")


def _tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold().translate(_HYPHENS)
    tokens = _TOKEN.findall(normalized)
    return tokens + [part for token in tokens if "-" in token for part in token.split("-")]


def _elapsed_ms(start: int) -> float:
    return (perf_counter_ns() - start) / 1_000_000


def _rank(scores: dict[CellAddress, float], limit: int) -> tuple[RankedCell, ...]:
    ordered = sorted(scores, key=lambda address: (-scores[address], address))[:limit]
    return tuple(RankedCell(address, scores[address]) for address in ordered)


class BM25Index:
    """BM25 with positive IDF and stable ordering for tied scores."""

    def __init__(self, fragments: Sequence[Fragment]) -> None:
        self._lengths: dict[CellAddress, int] = {}
        self._postings: dict[str, list[tuple[CellAddress, int]]] = defaultdict(list)
        for fragment in fragments:
            tokens = _tokens(fragment.text)
            self._lengths[fragment.address] = len(tokens)
            for token, count in Counter(tokens).items():
                self._postings[token].append((fragment.address, count))
        self._average = sum(self._lengths.values()) / len(fragments) if fragments else 0.0

    def search(
        self, query: str, eligible: set[CellAddress], limit: int,
    ) -> tuple[RankedCell, ...]:
        scores: dict[CellAddress, float] = defaultdict(float)
        k1, b = 1.2, 0.75
        for token in sorted(set(_tokens(query))):
            posting = self._postings.get(token)
            if not posting:
                continue
            idf = log1p((len(self._lengths) - len(posting) + 0.5) / (len(posting) + 0.5))
            for address, frequency in posting:
                if address in eligible:
                    norm = 1 - b + b * self._lengths[address] / self._average
                    scores[address] += idf * frequency * (k1 + 1) / (frequency + k1 * norm)
        return _rank(scores, limit)


def _unit_vector(vector: Sequence[float]) -> tuple[float, ...]:
    values = tuple(float(value) for value in vector)
    norm = sqrt(sumprod(values, values))
    if not isfinite(norm) or norm == 0:
        raise ValueError("Encoder returned a non-finite, empty or zero vector")
    return tuple(value / norm for value in values)


class DenseIndex:
    def __init__(self, fragments: Sequence[Fragment], encoder: Encoder) -> None:
        self.encoder = encoder
        accepted = []
        exclusions = []
        for fragment in fragments:
            count = encoder.count_tokens(fragment.text)
            if count <= encoder.max_tokens:
                accepted.append(fragment)
            else:
                exclusions.append(SkippedCell(fragment.address, count))
        vectors = encoder.encode_passages([fragment.text for fragment in accepted]) if accepted else ()
        self._vectors = {
            fragment.address: _unit_vector(vector)
            for fragment, vector in zip(accepted, vectors, strict=True)
        }
        if len({len(vector) for vector in self._vectors.values()}) > 1:
            raise ValueError("Encoder returned inconsistent passage dimensions")
        self.exclusions = tuple(exclusions)

    def search(
        self, query: str, eligible: set[CellAddress], limit: int,
    ) -> tuple[RankedCell, ...]:
        vectors = {address: vector for address, vector in self._vectors.items() if address in eligible}
        if not vectors:
            return ()
        query_vector = _unit_vector(self.encoder.encode_query(query))
        return _rank({address: sumprod(vector, query_vector) for address, vector in vectors.items()}, limit)


def reciprocal_rank_fusion(
    bm25: Sequence[RankedCell], bge: Sequence[RankedCell], k: int = 60,
) -> tuple[FusedCell, ...]:
    """Fuse unique ranks with equal weights, including candidates from either branch."""
    if k < 1:
        raise ValueError("RRF constant must be positive")
    positions: list[dict[CellAddress, int]] = []
    for branch in (bm25, bge):
        unique: dict[CellAddress, int] = {}
        for hit in branch:
            if hit.address not in unique:
                unique[hit.address] = len(unique) + 1
        positions.append(unique)
    lexical, dense = positions
    fused = []
    for address in lexical.keys() | dense.keys():
        ranks = (lexical.get(address), dense.get(address))
        score = sum(1 / (k + rank) for rank in ranks if rank is not None)
        fused.append(FusedCell(address, score, *ranks))
    return tuple(sorted(fused, key=lambda hit: (-hit.score, hit.address)))


class RetrievalIndex:
    """Build branch indexes once per snapshot and reuse them across queries."""

    def __init__(
        self, snapshot: DocumentSnapshot, encoder: Encoder | None = None,
        *, config: SearchConfig = SearchConfig(),
    ) -> None:
        self.snapshot = snapshot
        self.config = config
        start = perf_counter_ns()
        fragments = tuple(render_fragment(cell) for cell in snapshot.cells)
        self._fragments = {fragment.address: fragment for fragment in fragments}
        self.fragment_build_ms = _elapsed_ms(start)
        start = perf_counter_ns()
        self._bm25 = BM25Index(fragments)
        self.bm25_build_ms = _elapsed_ms(start)
        start = perf_counter_ns()
        self._dense = DenseIndex(fragments, encoder) if encoder is not None else None
        self.bge_build_ms = _elapsed_ms(start) if self._dense is not None else None
        self.tokenizer_id = encoder.tokenizer_id if encoder is not None else "lexical-proxy-v1"
        self._count_tokens = encoder.count_tokens if encoder is not None else lambda text: len(_tokens(text))

    def _pack(
        self, seeds: tuple[CellAddress, ...],
    ) -> tuple[tuple[EvidenceSpan, ...], tuple[SkippedCell, ...], int]:
        citations = []
        skipped = []
        parts: list[str] = []
        total = 0
        for address in seeds:
            text = self._fragments[address].text
            count = self._count_tokens("\n\n".join([*parts, text]))
            if count > self.config.packet_tokens:
                skipped.append(SkippedCell(address, count))
                continue
            parts.append(text)
            total = count
            citations.append(self.snapshot.cite(address))
        return tuple(citations), tuple(skipped), total

    def pack_scope(
        self, catalog: ScopeCatalog, scope: LookupScope, *, max_cells: int,
        reference: CellAddress | None = None,
    ) -> ScopePacket:
        if catalog.snapshot is not self.snapshot:
            raise ValueError("The scope catalog must use the retrieval snapshot")
        candidates = catalog.candidates(scope)
        if not candidates:
            status = ScopePacketStatus.ABSENT_FROM_SNAPSHOT if catalog.complete else ScopePacketStatus.EMPTY
            return ScopePacket(status, 0)
        if reference is not None and self.snapshot.reference_targets(reference):
            candidates = tuple(dict.fromkeys((reference, *candidates)))
        if len(candidates) > max_cells:
            return ScopePacket(ScopePacketStatus.PACKET_LIMIT, len(candidates))
        citations, skipped, tokens = self._pack(candidates)
        if skipped:
            return ScopePacket(ScopePacketStatus.PACKET_LIMIT, len(candidates))
        return ScopePacket(ScopePacketStatus.PACKED, len(candidates), citations, tokens)

    def repack_hybrid(self, trace: SearchTrace, seed_k: int) -> SearchTrace:
        """Change the packet cutoff of a ranking produced by this index."""
        if not 1 <= seed_k <= self.config.candidate_k:
            raise ValueError("Expected 1 <= seed_k <= candidate_k")
        if trace.fusion_ms is None or trace.packing_ms is None:
            raise ValueError("Expected a completed hybrid search")
        start = perf_counter_ns()
        seeds = tuple(hit.address for hit in trace.fused[:seed_k])
        citations, skipped, count = self._pack(seeds)
        elapsed = _elapsed_ms(start)
        return replace(
            trace, seeds=seeds, citations=citations, packet_exclusions=skipped,
            packet_tokens=count, packing_ms=elapsed,
            retrieval_ms=max(0.0, trace.retrieval_ms - trace.packing_ms) + elapsed,
        )

    def search(self, text: str, mode: SearchMode, *, entity: str | None = None) -> SearchTrace:
        if not text.strip():
            raise ValueError("Search text cannot be empty")
        if mode not in (SearchMode.BM25, SearchMode.BGE, SearchMode.HYBRID):
            raise ValueError(f"Unknown search mode: {mode}")
        if mode != SearchMode.BM25 and self._dense is None:
            raise ValueError(f"{mode} requires a dense encoder")

        start = perf_counter_ns()
        eligible = {
            address for address, fragment in self._fragments.items()
            if entity is None or fragment.entity in (None, entity)
        }
        lexical = dense = fused = ()
        bm25_ms = bge_ms = fusion_ms = None
        limit = self.config.candidate_k

        def search_bm25() -> tuple[tuple[RankedCell, ...], float]:
            start_branch = perf_counter_ns()
            ranking = self._bm25.search(text, eligible, limit)
            return ranking, _elapsed_ms(start_branch)

        if mode == SearchMode.HYBRID:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(search_bm25)
                start_branch = perf_counter_ns()
                dense = self._dense.search(text, eligible, limit)
                bge_ms = _elapsed_ms(start_branch)
                lexical, bm25_ms = future.result()
            start_fusion = perf_counter_ns()
            fused = reciprocal_rank_fusion(lexical, dense, self.config.rrf_k)
            fusion_ms = _elapsed_ms(start_fusion)
            ranking = fused
        elif mode == SearchMode.BGE:
            start_branch = perf_counter_ns()
            dense = self._dense.search(text, eligible, limit)
            bge_ms = _elapsed_ms(start_branch)
            ranking = dense
        else:
            lexical, bm25_ms = search_bm25()
            ranking = lexical

        start_pack = perf_counter_ns()
        seeds = tuple(hit.address for hit in ranking[:self.config.seed_k])
        citations, skipped, count = self._pack(seeds)
        dense_exclusions = (
            tuple(item for item in self._dense.exclusions if item.address in eligible)
            if mode != SearchMode.BM25 else ()
        )
        return SearchTrace(
            bm25=lexical, bge=dense, fused=fused, seeds=seeds, citations=citations,
            dense_exclusions=dense_exclusions, packet_exclusions=skipped, packet_tokens=count,
            bm25_ms=bm25_ms, bge_ms=bge_ms, fusion_ms=fusion_ms,
            packing_ms=_elapsed_ms(start_pack), retrieval_ms=_elapsed_ms(start),
        )

    def lookup(
        self, text: str, spec: QuerySpec, mode: SearchMode,
        budget: Resources, policy: RoutingPolicy,
    ) -> tuple[SearchTrace, LookupResult, float]:
        trace = SearchTrace() if spec.scope.missing_fields() else self.search(
            text, mode, entity=spec.scope.entity,
        )
        start = perf_counter_ns()
        result = evaluate_lookup(spec, self.snapshot, trace.citations, budget, policy)
        return trace, result, _elapsed_ms(start)
