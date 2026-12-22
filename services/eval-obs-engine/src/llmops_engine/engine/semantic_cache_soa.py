"""DOD L3-resident Structure-of-Arrays (SoA) Semantic Cache with Numba parallel cosine search."""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np
from numba import njit, prange
from numpy.typing import NDArray

from llmops_engine.domain.constants import (
    DOMAIN_CODES,
    SEMANTIC_CACHE_CAPACITY,
    SEMANTIC_CACHE_DIM,
    SEMANTIC_CACHE_THRESHOLD,
)
from llmops_engine.domain.types import DomainId


def text_to_embedding_64d(text: str, dim: int = SEMANTIC_CACHE_DIM) -> NDArray[np.float32]:
    """Deterministic, zero-allocation-friendly 64D L2-normalized feature-hashing embedding."""
    vec = np.zeros(dim, dtype=np.float32)
    clean = " ".join(text.lower().strip().split())
    if not clean:
        return vec

    tokens = clean.split(" ")
    for tok in tokens:
        b = tok.encode("utf-8")
        h = zlib.crc32(b)
        idx = h % dim
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[idx] += sign

    if len(clean) >= 3:
        for i in range(len(clean) - 2):
            gram = clean[i : i + 3].encode("utf-8")
            h = zlib.crc32(gram)
            idx = h % dim
            sign = 1.0 if ((h >> 17) & 1) == 0 else -1.0
            vec[idx] += 0.5 * sign

    norm = float(np.linalg.norm(vec))
    if norm > 0.0:
        vec /= np.float32(norm)
    return vec


@njit(parallel=True, cache=False)
def _search_best_slot_numba(
    embeddings: NDArray[np.float32],
    domain_codes: NDArray[np.uint8],
    prompt_ids: NDArray[np.uint16],
    expires_at_ms: NDArray[np.int64],
    occupied: NDArray[np.uint8],
    active_count: int,
    query_vec: NDArray[np.float32],
    target_domain: int,
    target_prompt_id: int,
    now_ms: int,
) -> tuple[int, float]:
    n = active_count
    dim = embeddings.shape[1]
    scores = np.full(n, -1.0, dtype=np.float32)

    for i in prange(n):
        if (
            occupied[i] == 1
            and domain_codes[i] == target_domain
            and prompt_ids[i] == target_prompt_id
            and expires_at_ms[i] >= now_ms
        ):
            dot = np.float32(0.0)
            for d in range(dim):
                dot += embeddings[i, d] * query_vec[d]
            scores[i] = dot

    best_idx = -1
    best_sim = -1.0
    for i in range(n):
        s = float(scores[i])
        if s > best_sim:
            best_sim = s
            best_idx = i
    return best_idx, best_sim


@dataclass(frozen=True, slots=True)
class CacheLookupResult:
    """Result of an isolated SoA semantic cache lookup."""

    hit: bool
    similarity: float
    response_text: str | None
    slot_idx: int


class SemanticCacheSoA:
    """Contiguous SoA Semantic Cache sized to stay hot in L3 cache (4.0 MiB embeddings)."""

    def __init__(
        self,
        capacity: int = SEMANTIC_CACHE_CAPACITY,
        dim: int = SEMANTIC_CACHE_DIM,
        similarity_threshold: float = SEMANTIC_CACHE_THRESHOLD,
        ttl_ms: int = 86_400_000,
    ) -> None:
        self.capacity = capacity
        self.dim = dim
        self.similarity_threshold = similarity_threshold
        self.ttl_ms = ttl_ms

        # Hot contiguous arrays
        self.embeddings: NDArray[np.float32] = np.zeros((capacity, dim), dtype=np.float32)
        self.domain_codes: NDArray[np.uint8] = np.zeros(capacity, dtype=np.uint8)
        self.prompt_ids: NDArray[np.uint16] = np.zeros(capacity, dtype=np.uint16)
        self.expires_at_ms: NDArray[np.int64] = np.zeros(capacity, dtype=np.int64)
        self.hit_counts: NDArray[np.uint32] = np.zeros(capacity, dtype=np.uint32)
        self.occupied: NDArray[np.uint8] = np.zeros(capacity, dtype=np.uint8)

        # Cold string payload storage separated from hot arrays
        self._responses: list[str] = [""] * capacity
        self._prompt_map: dict[str, int] = {}
        self._write_cursor = 0
        self._active_count = 0

    def _get_or_register_prompt_id(self, prompt_version: str) -> int:
        existing = self._prompt_map.get(prompt_version)
        if existing is not None:
            return existing
        new_id = len(self._prompt_map)
        self._prompt_map[prompt_version] = new_id
        return new_id

    @property
    def hot_bytes(self) -> int:
        """Total memory footprint of hot SoA arrays in bytes."""
        return (
            self.embeddings.nbytes
            + self.domain_codes.nbytes
            + self.prompt_ids.nbytes
            + self.expires_at_ms.nbytes
            + self.hit_counts.nbytes
            + self.occupied.nbytes
        )

    def insert(
        self,
        *,
        domain_id: DomainId,
        prompt_version: str,
        query_text: str,
        response_text: str,
        now_ms: int,
    ) -> int:
        """Insert a query/response pair into the ring-buffer SoA cache."""
        slot = self._write_cursor
        self._write_cursor = (self._write_cursor + 1) % self.capacity
        if self._active_count < self.capacity:
            self._active_count += 1

        vec = text_to_embedding_64d(query_text, dim=self.dim)
        self.embeddings[slot, :] = vec
        self.domain_codes[slot] = DOMAIN_CODES[domain_id]
        self.prompt_ids[slot] = self._get_or_register_prompt_id(prompt_version)
        self.expires_at_ms[slot] = now_ms + self.ttl_ms
        self.hit_counts[slot] = 0
        self.occupied[slot] = 1
        self._responses[slot] = response_text
        return slot

    def lookup(
        self,
        *,
        domain_id: DomainId,
        prompt_version: str,
        query_text: str,
        now_ms: int,
    ) -> CacheLookupResult:
        """Search hot SoA arrays strictly isolated by (domain_id, prompt_version) and TTL."""
        if self._active_count == 0 or prompt_version not in self._prompt_map:
            return CacheLookupResult(hit=False, similarity=0.0, response_text=None, slot_idx=-1)

        query_vec = text_to_embedding_64d(query_text, dim=self.dim)
        best_idx, best_sim = _search_best_slot_numba(
            self.embeddings,
            self.domain_codes,
            self.prompt_ids,
            self.expires_at_ms,
            self.occupied,
            self._active_count,
            query_vec,
            DOMAIN_CODES[domain_id],
            self._prompt_map[prompt_version],
            now_ms,
        )
        if best_idx >= 0 and best_sim >= self.similarity_threshold:
            self.hit_counts[best_idx] += 1
            return CacheLookupResult(
                hit=True,
                similarity=round(best_sim, 6),
                response_text=self._responses[best_idx],
                slot_idx=best_idx,
            )
        return CacheLookupResult(
            hit=False,
            similarity=round(max(0.0, best_sim), 6),
            response_text=None,
            slot_idx=-1,
        )
