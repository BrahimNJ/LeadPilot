"""Keep the memory index in step with the CRM.

The index is derived data: `sync` rebuilds whatever changed from the activities and deals,
so it is never out of date when a search runs, and it can be dropped at any time.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.memory.documents import Passage, activity_passage, deal_passage
from app.memory.embeddings import Embedder, EmbeddingError
from app.models import Activity, Contact, Deal, MemoryDocument, utcnow

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncReport:
    added: int = 0
    updated: int = 0
    removed: int = 0
    embedded: int = 0
    embedding_error: str | None = None


def passages(session: Session) -> list[Passage]:
    """Every passage the CRM holds today, one per activity and one per deal."""
    load = selectinload(Contact.company)
    found = [
        activity_passage(a, a.contact, a.contact.company)
        for a in session.scalars(
            select(Activity).options(selectinload(Activity.contact).options(load))
        )
    ]
    found += [
        deal_passage(d, d.contact, d.contact.company)
        for d in session.scalars(select(Deal).options(selectinload(Deal.contact).options(load)))
    ]
    return found


def sync(session: Session, embedder: Embedder | None = None) -> SyncReport:
    """Bring the index up to date, and embed the passages that have no embedding yet."""
    stored = {doc.source: doc for doc in session.scalars(select(MemoryDocument))}
    added = updated = 0
    for passage in passages(session):
        doc = stored.pop(passage.source, None)
        if doc is None:
            session.add(_document(passage))
            added += 1
        elif doc.digest != passage.digest or doc.contact_id != passage.contact_id:
            doc.title, doc.text, doc.contact_id = passage.title, passage.text, passage.contact_id
            doc.digest = passage.digest
            doc.embedding = doc.embedding_model = None
            doc.indexed_at = utcnow()
            updated += 1
    for gone in stored.values():
        session.delete(gone)
    session.flush()

    embedded, error = _embed_missing(session, embedder) if embedder else (0, None)
    return SyncReport(added, updated, len(stored), embedded, error)


def _document(passage: Passage) -> MemoryDocument:
    return MemoryDocument(
        source=passage.source,
        contact_id=passage.contact_id,
        title=passage.title,
        text=passage.text,
        digest=passage.digest,
    )


def _embed_missing(session: Session, embedder: Embedder) -> tuple[int, str | None]:
    missing = [
        doc
        for doc in session.scalars(select(MemoryDocument))
        if doc.embedding is None or doc.embedding_model != embedder.model
    ]
    if not missing:
        return 0, None
    try:
        vectors = embedder.embed([f"{d.title}\n{d.text}" for d in missing], "document")
    except EmbeddingError as exc:
        # Search still works on words; the passages are embedded on the next sync.
        log.warning("memory: %d passages left without embeddings: %s", len(missing), exc)
        return 0, str(exc)
    for doc, vector in zip(missing, vectors, strict=True):
        doc.embedding, doc.embedding_model = vector, embedder.model
    session.flush()
    return len(missing), None
