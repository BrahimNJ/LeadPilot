"""Closed deals that look like this one: what happened to deals like it before.

A deal is described by its profile: the deal's own passage (size, stage, industry, role of
the contact) and every activity logged with its contact (objections, competitors, delays).
Profiles are compared the way a search compares passages: by shared words, weighted by how
rare they are, and, when passages have embeddings, by the mean of their embeddings.
"""

import math
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.pipeline import Stage
from app.memory import bm25
from app.memory.embeddings import Embedder, cosine
from app.memory.index import sync
from app.memory.search import Hit, fuse
from app.memory.text import terms
from app.models import Deal, MemoryDocument

CLOSED = (Stage.WON, Stage.LOST)
EVIDENCE = 2  # passages shown per similar deal, the ones closest to this deal
SHARED_TERMS = 6
# Words every passage title contains (see app.memory.documents): they explain nothing.
TEMPLATE_WORDS = frozenset(
    [
        "deal",
        "amount",
        "eur",
        "stage",
        "opened",
        "expected",
        "close",
        "closed",
        "contact",
        "role",
        "industry",
        "company",
        "size",
        "employee",
        "note",
        "call",
        "email",
        "meeting",
    ]
)


@dataclass(frozen=True)
class SimilarDeal:
    deal_id: int
    title: str
    stage: str
    amount: int
    contact_id: int
    score: float
    shared_terms: list[str]
    evidence: list[Hit]


def similar_deals(
    session: Session, deal_id: int, limit: int = 5, embedder: Embedder | None = None
) -> list[SimilarDeal]:
    """Closed deals of other contacts, most similar first. LookupError if no such deal."""
    target = session.get(Deal, deal_id)
    if target is None:
        raise LookupError(f"deal {deal_id} not found")
    sync(session, embedder)

    docs = list(session.scalars(select(MemoryDocument)))
    by_source = {d.source: d for d in docs}
    activities: dict[int, list[MemoryDocument]] = {}
    for doc in docs:
        if doc.source.startswith("activity:"):
            activities.setdefault(doc.contact_id, []).append(doc)

    def profile(deal: Deal) -> list[MemoryDocument]:
        own = by_source.get(f"deal:{deal.id}")
        return ([own] if own else []) + activities.get(deal.contact_id, [])

    candidates = list(
        session.scalars(
            select(Deal)
            .where(Deal.stage.in_(CLOSED), Deal.contact_id != target.contact_id)
            .order_by(Deal.id)
        )
    )
    if not candidates:
        return []

    query = _terms(profile(target))
    profiles = [profile(d) for d in candidates]
    candidate_terms = [_terms(p) for p in profiles]
    words = bm25.rank(query, candidate_terms)
    rankings = [[i for i in _best(words) if words[i] > 0]]
    meaning = _by_meaning(profile(target), profiles, embedder)
    if meaning:
        rankings.append(meaning)

    rarity = _rarity(candidate_terms)
    results = []
    for i, score in fuse(rankings)[:limit]:
        deal = candidates[i]
        results.append(
            SimilarDeal(
                deal_id=deal.id,
                title=deal.title,
                stage=deal.stage,
                amount=deal.amount,
                contact_id=deal.contact_id,
                score=round(score, 6),
                shared_terms=_shared(query, candidate_terms[i], rarity),
                evidence=_evidence(query, activities.get(deal.contact_id, [])),
            )
        )
    return results


def _terms(docs: list[MemoryDocument]) -> list[str]:
    return [t for d in docs for t in terms(f"{d.title} {d.text}")]


def _best(scores: list[float]) -> list[int]:
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def _rarity(corpus: list[list[str]]) -> dict[str, float]:
    frequency: Counter[str] = Counter()
    for document in corpus:
        frequency.update(set(document))
    return {t: math.log(1 + len(corpus) / n) for t, n in frequency.items()}


def _shared(query: list[str], candidate: list[str], rarity: dict[str, float]) -> list[str]:
    # Words both deals use, rarest first: "soc" says more about two deals than "call".
    common = {
        t
        for t in set(query) & set(candidate)
        if t.isalpha() and len(t) > 2 and t not in TEMPLATE_WORDS
    }
    return sorted(common, key=lambda t: (-rarity.get(t, 0.0), t))[:SHARED_TERMS]


def _evidence(query: list[str], docs: list[MemoryDocument]) -> list[Hit]:
    scores = bm25.rank(query, [terms(f"{d.title} {d.text}") for d in docs])
    best = [i for i in _best(scores) if scores[i] > 0][:EVIDENCE]
    return [
        Hit(docs[i].source, docs[i].contact_id, docs[i].title, docs[i].text, round(scores[i], 3))
        for i in best
    ]


def _mean(docs: list[MemoryDocument], model: str) -> list[float] | None:
    vectors = [d.embedding for d in docs if d.embedding and d.embedding_model == model]
    if not vectors:
        return None
    return [sum(column) / len(vectors) for column in zip(*vectors, strict=True)]


def _by_meaning(
    target: list[MemoryDocument], profiles: list[list[MemoryDocument]], embedder: Embedder | None
) -> list[int]:
    if embedder is None or (center := _mean(target, embedder.model)) is None:
        return []
    similarity = {}
    for i, docs in enumerate(profiles):
        if (vector := _mean(docs, embedder.model)) is not None:
            similarity[i] = cosine(center, vector)
    return sorted(similarity, key=lambda i: (-similarity[i], i))
