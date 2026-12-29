from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import select

from app.actions.graph import Deps, build
from app.actions.proposers import OfflineProposer, Request
from app.actions.schemas import Plan, ProposedAction
from app.models import Task
from tests.crm_records import kibo

CONFIG = {"configurable": {"thread_id": "proposal-1"}}


class Scripted:
    """A proposer that returns these plans in turn, and keeps what it was asked."""

    model = "scripted"

    def __init__(self, *plans):
        self.plans = list(plans)
        self.requests: list[Request] = []

    def propose(self, request):
        self.requests.append(request)
        return self.plans[min(len(self.requests), len(self.plans)) - 1]


def task(title, **fields):
    return ProposedAction(kind="create_task", title=title, reason="r", **fields)


@pytest.fixture
def crm(session):
    return kibo(session)


@pytest.fixture
def start(session, crm):
    graph = build(InMemorySaver())

    def begin(proposer, **deps):
        context = Deps(session, proposer, date(2026, 12, 29), **deps)
        graph.invoke(
            {"contact_id": crm.contact.id, "deal_id": None, "goal": None, "revisions": 0},
            CONFIG,
            context=context,
        )
        return lambda decision: graph.invoke(Command(resume=decision), CONFIG, context=context)

    return graph, begin


def open_tasks(session, crm):
    return [t.title for t in session.scalars(select(Task).where(Task.contact_id == crm.contact.id))]


def test_it_pauses_for_review_with_the_checked_actions(start, session, crm):
    graph, begin = start
    begin(Scripted(Plan(summary="s", actions=[task("Call Sarah"), task("Send the pricing grid")])))

    state = graph.get_state(CONFIG)
    assert state.next == ("review",)
    assert [a["problem"] for a in state.values["actions"]] == [
        None,
        "an open task already has this title",
    ]
    assert state.interrupts[0].value["summary"] == "s"
    assert open_tasks(session, crm) == ["Send the pricing grid"]  # nothing written yet


def test_approving_runs_the_actions_without_a_problem(start, session, crm):
    graph, begin = start
    resume = begin(
        Scripted(Plan(summary="s", actions=[task("Call Sarah"), task("Send the pricing grid")]))
    )

    resume({"decision": "approve"})

    results = graph.get_state(CONFIG).values["results"]
    assert [(r["index"], r["status"]) for r in results] == [(0, "done")]
    assert sorted(open_tasks(session, crm)) == ["Call Sarah", "Send the pricing grid"]


def test_approving_some_actions_runs_only_those(start, session, crm):
    graph, begin = start
    resume = begin(Scripted(Plan(summary="s", actions=[task("A"), task("B")])))

    resume({"decision": "approve", "actions": [1]})

    assert [r["index"] for r in graph.get_state(CONFIG).values["results"]] == [1]
    assert "A" not in open_tasks(session, crm)


def test_rejecting_ends_it_and_writes_nothing(start, session, crm):
    graph, begin = start
    resume = begin(Scripted(Plan(summary="s", actions=[task("A")])))

    resume({"decision": "reject"})

    state = graph.get_state(CONFIG)
    assert state.next == ()
    assert "results" not in state.values
    assert open_tasks(session, crm) == ["Send the pricing grid"]


def test_a_revision_proposes_again_with_the_feedback(start, session, crm):
    proposer = Scripted(
        Plan(summary="first", actions=[task("Email Sarah")]),
        Plan(summary="second", actions=[task("Call Sarah")]),
    )
    graph, begin = start
    resume = begin(proposer)

    resume({"decision": "revise", "feedback": "She prefers calls"})

    state = graph.get_state(CONFIG)
    assert state.next == ("review",)
    assert (state.values["summary"], state.values["revisions"]) == ("second", 1)
    second = proposer.requests[1]
    assert second.feedback == "She prefers calls"
    assert second.previous.actions[0].title == "Email Sarah"


def test_revisions_stop_at_the_limit(start):
    graph, begin = start
    resume = begin(Scripted(Plan(summary="s", actions=[task("A")])), max_revisions=1)

    resume({"decision": "revise", "feedback": "again"})
    resume({"decision": "revise", "feedback": "and again"})

    assert graph.get_state(CONFIG).next == ()


def test_nothing_to_approve_ends_without_a_pause(start):
    graph, begin = start
    begin(Scripted(Plan(summary="all good", actions=[])))

    state = graph.get_state(CONFIG)
    assert state.next == ()
    assert state.values["summary"] == "all good"


def test_the_offline_proposer_runs_end_to_end(start, session, crm):
    _, begin = start
    resume = begin(OfflineProposer())

    resume({"decision": "approve"})

    assert "Follow up on Kibo rollout" in open_tasks(session, crm)
    assert "Send the email: Following up on Kibo rollout" in open_tasks(session, crm)


def test_a_finished_run_does_not_run_twice(start, session, crm):
    _, begin = start
    resume = begin(Scripted(Plan(summary="s", actions=[task("Call Sarah")])))

    resume({"decision": "approve"})
    resume({"decision": "approve"})

    assert open_tasks(session, crm).count("Call Sarah") == 1
