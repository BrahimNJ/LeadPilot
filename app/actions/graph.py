"""The proposal workflow, as a LangGraph graph that pauses for a person.

    propose -> check -> review (pause) -> execute
       ^                  |
       +---- revise ------+   reject, or nothing to approve: the end

`review` calls `interrupt()`: the run stops there and its state goes to the checkpointer,
under the proposal's thread ID. It resumes when a person decides, maybe on another server
instance or days later, with `Command(resume=decision)`. A request for another try goes
back to `propose` with the person's feedback, at most `max_revisions` times.

What a run needs but must not be saved (the database session, the proposer) travels in
the run's context, not in its state: the state holds only plain JSON.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, NotRequired, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.actions.execute import run
from app.actions.proposers import Proposer, Request
from app.actions.rules import check_all
from app.actions.schemas import ActionResult, CheckedAction, Plan, ProposedAction
from app.ai.context import load
from app.models import Contact, Deal


class Decision(TypedDict):
    decision: Literal["approve", "reject", "revise"]
    # approve: the indexes to carry out; None means every action without a problem.
    actions: NotRequired[list[int] | None]
    feedback: NotRequired[str | None]


class State(TypedDict):
    contact_id: int
    deal_id: int | None
    goal: str | None
    revisions: int
    summary: NotRequired[str]
    actions: NotRequired[list[dict[str, Any]]]  # CheckedAction
    model: NotRequired[str]
    feedback: NotRequired[str | None]
    decision: NotRequired[Decision]
    results: NotRequired[list[dict[str, Any]]]  # ActionResult


@dataclass(frozen=True)
class Deps:
    session: Session
    proposer: Proposer
    today: date
    max_revisions: int = 2


def _contact(session: Session, state: State) -> Contact:
    contact = session.get(Contact, state["contact_id"])
    if contact is None:
        raise LookupError(f"contact {state['contact_id']} no longer exists")
    return contact


def propose(state: State, runtime: Runtime[Deps]) -> dict[str, Any]:
    """Read the contact's record as it is now, and ask the proposer for a plan."""
    session = runtime.context.session
    contact = _contact(session, state)
    deal = session.get(Deal, state["deal_id"]) if state["deal_id"] is not None else None
    previous = None
    if state.get("feedback") is not None and "actions" in state:
        previous = Plan(
            summary=state.get("summary", ""),
            actions=[CheckedAction(**a) for a in state["actions"]],
        )
    request = Request(load(session, contact), deal, state["goal"], state.get("feedback"), previous)
    plan = runtime.context.proposer.propose(request)
    return {
        "summary": plan.summary,
        "actions": [a.model_dump(mode="json") for a in plan.actions],
        "model": runtime.context.proposer.model,
    }


def check(state: State, runtime: Runtime[Deps]) -> dict[str, Any]:
    """Give each action the rules' verdict; the model's output is never trusted as is."""
    session = runtime.context.session
    # A previous verdict is dropped: each check starts from the actions alone.
    plan = [ProposedAction.model_validate(a) for a in state.get("actions", [])]
    checked = check_all(session, _contact(session, state), plan)
    return {"actions": [a.model_dump(mode="json") for a in checked]}


def review(state: State) -> dict[str, Any]:
    """Pause until a person decides. On resume, `interrupt` returns their decision."""
    decision: Decision = interrupt({"summary": state.get("summary"), "actions": state["actions"]})
    update: dict[str, Any] = {"decision": decision}
    if decision["decision"] == "revise":
        update |= {"feedback": decision.get("feedback") or "", "revisions": state["revisions"] + 1}
    return update


def execute(state: State, runtime: Runtime[Deps]) -> dict[str, Any]:
    """Carry out the approved actions; any that no longer pass the rules is skipped."""
    session = runtime.context.session
    contact = _contact(session, state)
    actions = [CheckedAction(**a) for a in state["actions"]]
    chosen = state["decision"].get("actions")
    if chosen is None:
        chosen = [i for i, a in enumerate(actions) if a.problem is None]
    results: list[ActionResult] = []
    for index in chosen:
        action = actions[index]
        if action.problem is not None:
            results.append(
                ActionResult(index=index, kind=action.kind, status="skipped", detail=action.problem)
            )
        else:
            results.append(run(session, contact, index, action, runtime.context.today))
    return {"results": [r.model_dump(mode="json") for r in results]}


def _after_check(state: State) -> str:
    approvable = any(a["problem"] is None for a in state.get("actions", []))
    return "review" if approvable else END


def _after_review(state: State, runtime: Runtime[Deps]) -> str:
    decision = state["decision"]["decision"]
    if decision == "approve":
        return "execute"
    if decision == "revise" and state["revisions"] <= runtime.context.max_revisions:
        return "propose"
    return END


def build(checkpointer: BaseCheckpointSaver[Any]) -> Any:
    """The compiled graph. A checkpointer is required: it is what makes the pause last."""
    graph = StateGraph(State, context_schema=Deps)
    graph.add_node("propose", propose)
    graph.add_node("check", check)
    graph.add_node("review", review)
    graph.add_node("execute", execute)
    graph.add_edge(START, "propose")
    graph.add_edge("propose", "check")
    graph.add_conditional_edges("check", _after_check, ["review", END])
    graph.add_conditional_edges("review", _after_review, ["execute", "propose", END])
    graph.add_edge("execute", END)
    return graph.compile(checkpointer=checkpointer)
