"""Hybrid search over the CRM's memory: words (BM25) and, when available, meaning.

The two rankings are merged with reciprocal rank fusion (RRF): a passage scores 1/(60 + rank)
in each list it appears in. RRF needs no tuning between scores of different kinds, and a
passage near the top of both lists beats one at the top of only one.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.memory import bm25
from app.memory.embeddings import Embedder, EmbeddingError, cosine
from app.memory.index import sync
from app.memory.text import terms
from app.models import MemoryDocument

log = logging.getLogger(__name__)

RRF_K = 60
# How deep each ranking goes before fusion: enough for a good passage ranked low by one
# method to be pulled up by the other.
DEPTH = 50

Method = Literal["words", "hybrid"]


@dataclass(frozen=True)
class Hit:
    source: str
    contact_id: int
    title: str
    text: str
    score: float


@dataclass(frozen=True)
class Results:
    hits: list[Hit]
    method: Method


def fuse(rankings: Sequence[Sequence[int]], k: int = RRF_K) -> list[tuple[int, float]]:
    """Reciprocal rank fusion of several rankings of the same items, best first."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


def search(
    session: Session,
    query: str,
    limit: int = 8,
    contact_id: int | None = None,
    kind: Literal["activity", "deal"] | None = None,
    embedder: Embedder | None = None,
    exclude: Sequence[str] = (),
) -> Results:
    sync(session, embedder)
    stmt = select(MemoryDocument).order_by(MemoryDocument.id)
    if contact_id is not None:
        stmt = stmt.where(MemoryDocument.contact_id == contact_id)
    if kind is not None:
        stmt = stmt.where(MemoryDocument.source.startswith(f"{kind}:"))
    docs = [d for d in session.scalars(stmt) if d.source not in exclude]
    if not docs:
        return Results([], "words")

    word_scores = bm25.rank(terms(query), [terms(f"{d.title} {d.text}") for d in docs])
    by_words = [i for i in _best(word_scores) if word_scores[i] > 0][:DEPTH]
    rankings: list[list[int]] = [by_words]
    method: Method = "words"
    by_meaning = _by_meaning(query, docs, embedder) if embedder else None
    if by_meaning is not None:
        rankings.append(by_meaning)
        method = "hybrid"

    hits = [
        Hit(docs[i].source, docs[i].contact_id, docs[i].title, docs[i].text, round(score, 6))
        for i, score in fuse(rankings)[:limit]
    ]
    return Results(hits, method)


def _best(scores: Sequence[float]) -> list[int]:
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def _by_meaning(query: str, docs: list[MemoryDocument], embedder: Embedder) -> list[int] | None:
    embedded = [
        i for i, d in enumerate(docs) if d.embedding and d.embedding_model == embedder.model
    ]
    if not embedded:
        return None
    try:
        (vector,) = embedder.embed([query], "query")
    except EmbeddingError as exc:
        log.warning("memory: searching on words only: %s", exc)
        return None
    similarity = {i: cosine(vector, docs[i].embedding or []) for i in embedded}
    return sorted(embedded, key=lambda i: (-similarity[i], i))[:DEPTH]
