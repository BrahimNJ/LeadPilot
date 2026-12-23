"""Embeddings: find passages that mean the same thing in other words. Optional.

Without a key the memory ranks on words alone (BM25), which already finds most answers in a
CRM, where people reuse the same product names and terms. With VOYAGE_API_KEY set, each
passage also gets an embedding, and a search ranks by meaning too: "they went quiet" finds
"no answer since the demo".
"""

import logging
import math
from collections.abc import Sequence
from typing import Literal, Protocol

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

Kind = Literal["document", "query"]


class EmbeddingError(Exception):
    """The embedding provider could not be reached or returned something unusable."""


class Embedder(Protocol):
    model: str

    def embed(self, texts: Sequence[str], kind: Kind) -> list[list[float]]: ...


class VoyageEmbedder:
    """Voyage AI embeddings, the provider Anthropic recommends, over its HTTP API."""

    URL = "https://api.voyageai.com/v1/embeddings"
    BATCH = 128

    def __init__(
        self, api_key: str, model: str = "voyage-3.5", client: httpx.Client | None = None
    ) -> None:
        self.model = model
        self._key = api_key
        self._client = client or httpx.Client(timeout=30.0)

    def embed(self, texts: Sequence[str], kind: Kind) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.BATCH):
            vectors.extend(self._batch(texts[start : start + self.BATCH], kind))
        return vectors

    def _batch(self, texts: Sequence[str], kind: Kind) -> list[list[float]]:
        try:
            response = self._client.post(
                self.URL,
                headers={"Authorization": f"Bearer {self._key}"},
                json={"input": list(texts), "model": self.model, "input_type": kind},
            )
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"embedding provider unreachable: {exc}") from exc
        if response.status_code != 200:
            raise EmbeddingError(f"embedding provider returned HTTP {response.status_code}")
        try:
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            vectors = [[float(x) for x in item["embedding"]] for item in data]
        except (ValueError, KeyError, TypeError) as exc:
            raise EmbeddingError("embedding provider returned an unreadable answer") from exc
        if len(vectors) != len(texts):
            raise EmbeddingError(f"asked for {len(texts)} embeddings, got {len(vectors)}")
        return vectors


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity: 1 for the same direction, 0 for unrelated, -1 for opposite."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def from_settings(settings: Settings) -> Embedder | None:
    """The embedder the settings ask for, or none without VOYAGE_API_KEY."""
    if not settings.voyage_api_key:
        return None
    return VoyageEmbedder(settings.voyage_api_key, settings.embedding_model)
