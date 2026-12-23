import pytest

from app.memory.search import fuse, search
from app.models import Activity, Contact, Deal


class MeaningEmbedder:
    """Puts texts about silence on one axis and everything else on another."""

    model = "meaning-1"

    def embed(self, texts, kind):
        quiet = ("quiet", "no answer", "silence", "ghost")
        return [[1.0, 0.0] if any(q in t.lower() for q in quiet) else [0.0, 1.0] for t in texts]


@pytest.fixture
def crm(session):
    ines = Contact(first_name="Ines", last_name="Moreau", email="i@h.io")
    tom = Contact(first_name="Tom", last_name="Weber", email="t@k.de")
    session.add_all(
        [
            Activity(
                contact=ines,
                kind="email",
                subject="Security questionnaire",
                body="Their CISO wants the SOC 2 report before signing.",
            ),
            Activity(
                contact=ines,
                kind="call",
                subject="Pricing call",
                body="They found the per-seat price too high.",
            ),
            Activity(
                contact=tom,
                kind="note",
                subject="No answer since the demo",
                body="Three follow-ups, nothing back.",
            ),
            Deal(title="Helio pilot", amount=8000, stage="lost", contact=ines),
        ]
    )
    session.flush()
    return {"ines": ines, "tom": tom}


def test_rrf_rewards_items_ranked_well_by_both_lists():
    fused = [item for item, _ in fuse([[1, 2, 3], [3, 1, 4]])]
    assert fused[0] == 1  # second and first beats first and absent
    assert set(fused) == {1, 2, 3, 4}


def test_words_find_the_passage_that_answers(session, crm):
    results = search(session, "what did their CISO ask about security?")

    assert results.method == "words"
    assert "Security questionnaire" in results.hits[0].title


def test_accents_do_not_stop_a_match(session, crm):
    assert "Pricing call" in search(session, "PRICE trop élevé, per-seat").hits[0].title


def test_nothing_matching_returns_nothing(session, crm):
    assert search(session, "kubernetes migration").hits == []


def test_a_search_can_be_limited_to_one_contact_or_kind(session, crm):
    mine = search(session, "demo answer security price", contact_id=crm["tom"].id)
    assert {h.contact_id for h in mine.hits} == {crm["tom"].id}

    deals = search(session, "Helio pilot", kind="deal")
    assert [h.source.split(":")[0] for h in deals.hits] == ["deal"]


def test_meaning_finds_what_words_miss(session, crm):
    words = search(session, "the prospect went quiet")
    hybrid = search(session, "the prospect went quiet", embedder=MeaningEmbedder())

    assert words.hits == []
    assert hybrid.method == "hybrid"
    assert "No answer since the demo" in hybrid.hits[0].title


def test_new_records_are_searchable_at_once(session, crm):
    session.add(Activity(contact=crm["tom"], kind="email", subject="Procurement portal access"))
    session.flush()

    assert "Procurement portal" in search(session, "procurement").hits[0].title


class FailingQueryEmbedder(MeaningEmbedder):
    def embed(self, texts, kind):
        if kind == "query":
            from app.memory.embeddings import EmbeddingError

            raise EmbeddingError("down")
        return super().embed(texts, kind)


def test_an_embedding_outage_at_query_time_falls_back_to_words(session, crm):
    results = search(session, "security questionnaire", embedder=FailingQueryEmbedder())

    assert results.method == "words"
    assert "Security questionnaire" in results.hits[0].title
