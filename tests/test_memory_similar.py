import pytest

from app.memory.similar import similar_deals
from app.models import Activity, Company, Contact, Deal


def customer(session, name, industry, *notes, stage="lost", amount=10000):
    company = Company(name=name, industry=industry)
    contact = Contact(
        first_name=name, last_name="Buyer", email=f"buyer@{name.lower()}.io", company=company
    )
    deal = Deal(title=f"{name} rollout", amount=amount, stage=stage, contact=contact)
    session.add_all([contact, deal])
    session.add_all(Activity(contact=contact, kind="note", subject=s, body=b) for s, b in notes)
    session.flush()
    return deal


@pytest.fixture
def history(session):
    return {
        "security": customer(
            session,
            "Orbit",
            "Fintech",
            ("Security review", "The CISO asked for our SOC 2 report and a pentest."),
            ("Stalled", "Security questionnaire unanswered for three weeks, deal lost."),
        ),
        "price": customer(
            session,
            "Kumo",
            "Retail",
            ("Pricing", "Asked for an annual discount, agreed on 15 percent."),
            stage="won",
        ),
        "competitor": customer(
            session,
            "Vega",
            "Logistics",
            ("Lost to a competitor", "They chose a cheaper CRM with fewer features."),
        ),
        "open": customer(
            session,
            "Nova",
            "Fintech",
            ("Security", "Their CISO wants SOC 2 evidence."),
            stage="negotiation",
        ),
    }


def test_the_closest_closed_deal_comes_first_with_its_reasons(session, history):
    today = customer(
        session,
        "Helio",
        "Fintech",
        ("Security first", "The CISO needs our SOC 2 report and the security questionnaire."),
        stage="proposal",
    )

    (first, *rest) = similar_deals(session, today.id)

    assert first.deal_id == history["security"].id
    assert first.stage == "lost"
    assert {"soc", "ciso", "questionnaire"} <= set(first.shared_terms)
    assert any("Security" in e.title for e in first.evidence)
    assert all(r.score <= first.score for r in rest)


def test_only_closed_deals_of_other_customers_are_compared(session, history):
    found = {s.deal_id for s in similar_deals(session, history["security"].id, limit=10)}

    assert history["open"].id not in found  # still open: no outcome to learn from
    assert history["security"].id not in found  # itself


def test_an_unknown_deal_raises(session):
    with pytest.raises(LookupError):
        similar_deals(session, 999)


def test_no_history_gives_no_similar_deals(session):
    alone = customer(session, "Solo", "Retail", ("Intro", "First call."), stage="lead")

    assert similar_deals(session, alone.id) == []


class TopicEmbedder:
    """One axis per topic, so deals about the same thing point the same way."""

    model = "topic-1"
    TOPICS = ("security", "price", "competitor")

    def embed(self, texts, kind):
        return [[float(topic in t.lower()) for topic in self.TOPICS] for t in texts]


def test_embeddings_add_a_ranking_by_meaning(session, history):
    today = customer(
        session,
        "Helio",
        "Fintech",
        ("Security first", "Security is their main worry."),
        stage="proposal",
    )

    (first, *_) = similar_deals(session, today.id, embedder=TopicEmbedder())

    assert first.deal_id == history["security"].id
