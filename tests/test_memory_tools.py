import json

import pytest

from app.memory.tools import DEFINITIONS, Toolbox
from app.models import Activity, Company, Contact, Deal, Task


@pytest.fixture
def crm(session):
    helio = Company(name="Helio", industry="Energy")
    ines = Contact(
        first_name="Ines",
        last_name="Moreau",
        email="i@h.io",
        role="CTO",
        company=helio,
        score=82,
        score_details={"temperature": "hot"},
    )
    orbit = Contact(first_name="Olga", last_name="Ri", email="o@orbit.io")
    deal = Deal(title="Helio pilot", amount=8000, stage="proposal", contact=ines)
    session.add_all(
        [
            ines,
            orbit,
            deal,
            Activity(
                contact=ines,
                kind="email",
                subject="Security review",
                body="Their CISO wants the SOC 2 report.",
            ),
            Activity(
                contact=orbit,
                kind="note",
                subject="Security review stalled",
                body="SOC 2 questions unanswered, we lost it.",
            ),
            Deal(title="Orbit rollout", amount=12000, stage="lost", contact=orbit),
            Task(contact=ines, title="Send the SOC 2 report"),
        ]
    )
    session.flush()
    return {"ines": ines, "deal": deal}


def test_every_tool_has_a_closed_schema():
    for tool in DEFINITIONS:
        assert tool["input_schema"]["additionalProperties"] is False


def test_search_returns_citable_passages_and_remembers_them(session, crm):
    box = Toolbox(session)

    result = box.run("search_crm", {"query": "SOC 2", "contact_id": crm["ines"].id})

    (block,) = result.content
    assert block["type"] == "search_result"
    assert block["citations"] == {"enabled": True}
    assert block["content"] == [
        {"type": "text", "text": "Security review\nTheir CISO wants the SOC 2 report."}
    ]
    assert set(box.shown) == {block["source"]}


def test_a_search_with_no_match_says_so(session, crm):
    result = Toolbox(session).run("search_crm", {"query": "kubernetes"})

    assert result.content == "No record matches 'kubernetes'." and not result.is_error


def test_get_contact_gives_the_current_state(session, crm):
    data = json.loads(Toolbox(session).run("get_contact", {"contact_id": crm["ines"].id}).content)

    assert data["company"] == {"name": "Helio", "industry": "Energy"}
    assert (data["lead_score"], data["temperature"]) == (82, "hot")
    assert [d["title"] for d in data["deals"]] == ["Helio pilot"]
    assert data["open_tasks"][0]["title"] == "Send the SOC 2 report"


def test_list_deals_filters_by_stage(session, crm):
    data = json.loads(Toolbox(session).run("list_deals", {"stage": "lost"}).content)

    assert [d["title"] for d in data] == ["Orbit rollout"]


def test_similar_deals_are_citable_with_their_evidence(session, crm):
    box = Toolbox(session)

    blocks = box.run("similar_deals", {"deal_id": crm["deal"].id}).content

    assert blocks[0]["title"] == "Similar lost deal: Orbit rollout"
    assert "soc" in blocks[0]["content"][0]["text"]
    assert any("stalled" in b["title"] for b in blocks[1:])
    assert all(b["source"] in box.shown for b in blocks)


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("search_crm", {"query": ""}, "query"),
        ("search_crm", {"query": "x", "limit": 50}, "limit"),
        ("search_crm", {"query": "x", "drop": "table"}, "drop"),
        ("get_contact", {"contact_id": 999}, "No contact with id 999"),
        ("similar_deals", {"deal_id": 999}, "No deal with id 999"),
        ("delete_contact", {"contact_id": 1}, "Unknown tool"),
    ],
)
def test_bad_calls_come_back_as_errors_the_model_can_read(session, crm, name, arguments, message):
    result = Toolbox(session).run(name, arguments)

    assert result.is_error
    assert message in result.content
