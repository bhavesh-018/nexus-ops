"""Configurable embedding provider for pgvector HNSW semantic search (384 dimensions).

Defaults to DeterministicHashEmbeddingProvider so real pgvector cosine similarity search
works offline with zero external API keys; supports OpenAI embeddings when configured.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod

import httpx

from app.core.config import Settings
from app.models.knowledge import EMBEDDING_DIM

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Lightweight domain synonym folding so deterministic offline vectors cluster related SRE concepts
# (e.g. "postgres" <-> "database", "504" <-> "timeout", "oom" <-> "memory").
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "postgres": ("database", "db", "sql"),
    "postgresql": ("database", "db", "sql"),
    "db": ("database", "sql"),
    "pool": ("connection", "exhaustion", "saturation"),
    "exhausted": ("exhaustion", "saturation", "pool"),
    "504": ("timeout", "latency", "upstream"),
    "502": ("error", "upstream", "5xx"),
    "503": ("error", "unavailable", "5xx"),
    "500": ("error", "exception", "5xx"),
    "slow": ("latency", "timeout", "p95"),
    "oom": ("memory", "saturation", "crash"),
    "throttled": ("cpu", "saturation"),
}


class EmbeddingProvider(ABC):
    provider_name: str = "unknown"

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Return a normalized 384-dimensional embedding vector."""


class DeterministicHashEmbeddingProvider(EmbeddingProvider):
    """Offline feature-hashing embedding provider (L2-normalized 384-dim vector).

    Combines word unigrams, domain synonym expansion, and character trigrams into a
    signed feature hash so pgvector cosine similarity cleanly ranks related incidents
    and runbooks without requiring an external embeddings API key.
    """

    provider_name = "deterministic-hash-384"

    def embed_sync(self, text: str) -> list[float]:
        vec = [0.0] * EMBEDDING_DIM
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        weighted_features: list[tuple[str, float]] = []
        for tok in tokens:
            if len(tok) < 2:
                continue
            weighted_features.append((f"w:{tok}", 2.0))
            for syn in _SYNONYMS.get(tok, ()):
                weighted_features.append((f"w:{syn}", 1.2))
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    weighted_features.append((f"c:{tok[i : i + 3]}", 0.5))

        for feat, weight in weighted_features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % EMBEDDING_DIM
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [round(v / norm, 6) for v in vec]

    async def embed(self, text: str) -> list[float]:
        return self.embed_sync(text)


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI /v1/embeddings provider requesting 384 dimensions."""

    provider_name = "openai-embeddings"

    def __init__(
        self,
        api_key: str,
        model: str = "text-embedding-3-small",
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 20.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def embed(self, text: str) -> list[float]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": text[:8000], "dimensions": EMBEDDING_DIM},
            )
            resp.raise_for_status()
            vector = resp.json()["data"][0]["embedding"]
            return [float(x) for x in vector[:EMBEDDING_DIM]]


def create_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    if settings is None:
        return DeterministicHashEmbeddingProvider()
    choice = (settings.embedding_provider or "deterministic").strip().lower()
    if choice in ("deterministic", "mock", "local", ""):
        return DeterministicHashEmbeddingProvider()
    if choice == "openai":
        if not settings.llm_api_key:
            logger.warning(
                "EMBEDDING_PROVIDER=openai without LLM_API_KEY; falling back to deterministic"
            )
            return DeterministicHashEmbeddingProvider()
        return OpenAIEmbeddingProvider(
            api_key=settings.llm_api_key,
            model=settings.embedding_model or "text-embedding-3-small",
            base_url=settings.llm_base_url or "https://api.openai.com/v1",
            timeout=settings.llm_timeout_seconds,
        )
    raise ValueError(f"Unsupported EMBEDDING_PROVIDER: {settings.embedding_provider!r}")
