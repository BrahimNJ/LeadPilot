import pytest
from sqlalchemy import select

from app.memory.embeddings import EmbeddingError
from app.memory.index import SyncReport, sync
from app.models import Activity, Company, Contact, Deal, MemoryDocument


class FakeEmbedder:
    model = "fake-1"

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls: list[list[str]] = []

    def embed(self, texts, kind):
        if self.fail:
            raise EmbeddingError("down")
        self.calls.append(list(texts))
        return [[float(len(t)), 1.0] for t in texts]


@pytest.fixture
def contact(session):
    company = Company(name="Helio", industry="Energy")
    contact = Contact(first_name="Ines", last_name="Moreau", email="i@h.io", company=company)
    session.add(contact)
    session.flush()
    return contact


def docs(session):
    return {d.source: d for d in session.scalars(select(MemoryDocument))}


def test_every_activity_and_deal_gets_a_passage(session, contact):
    session.add(Activity(contact=contact, kind="call", subject="Discovery call"))
    session.add(Deal(title="Helio pilot", amount=8000, contact=contact))
    session.flush()

    report = sync(session)

    assert report.added == 2
    assert {s.split(":")[0] for s in docs(session)} == {"activity", "deal"}


def test_a_second_sync_changes_nothing(session, contact):
    session.add(Activity(contact=contact, kind="call", subject="Discovery call"))
    session.flush()
    sync(session)

    assert sync(session) == SyncReport()


def test_an_edited_record_is_reindexed_and_a_deleted_one_removed(session, contact):
    note = Activity(contact=contact, kind="note", subject="Budget unclear")
    call = Activity(contact=contact, kind="call", subject="Intro")
    session.add_all([note, call])
    session.flush()
    sync(session)

    note.subject = "Budget approved"
    session.delete(call)
    session.flush()
    report = sync(session)

    assert (report.updated, report.removed) == (1, 1)
    assert "Budget approved" in docs(session)[f"activity:{note.id}"].text
    assert f"activity:{call.id}" not in docs(session)


def test_passages_are_embedded_once(session, contact):
    session.add(Activity(contact=contact, kind="call", subject="Discovery call"))
    session.flush()
    embedder = FakeEmbedder()

    assert sync(session, embedder).embedded == 1
    assert sync(session, embedder).embedded == 0
    assert len(embedder.calls) == 1
    (doc,) = docs(session).values()
    assert doc.embedding_model == "fake-1" and doc.embedding is not None


def test_an_edit_clears_the_old_embedding(session, contact):
    note = Activity(contact=contact, kind="note", subject="Budget unclear")
    session.add(note)
    session.flush()
    embedder = FakeEmbedder()
    sync(session, embedder)

    note.subject = "Budget approved"
    session.flush()

    assert sync(session, embedder).embedded == 1
    assert "Budget approved" in embedder.calls[-1][0]


def test_an_embedding_outage_leaves_the_words_index_working(session, contact):
    session.add(Activity(contact=contact, kind="call", subject="Discovery call"))
    session.flush()

    report = sync(session, FakeEmbedder(fail=True))

    assert report.added == 1 and report.embedded == 0
    assert report.embedding_error == "down"
    (doc,) = docs(session).values()
    assert doc.embedding is None
