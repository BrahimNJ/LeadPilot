"""What the agent may propose, and what becomes of each proposal."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ActionKind = Literal["create_task", "log_note", "draft_email", "move_deal"]
# A win is for a person to record: the agent may move a deal forward or mark it lost.
ProposableStage = Literal["qualified", "proposal", "negotiation", "lost"]
ProposalStatus = Literal["pending", "executed", "rejected", "expired", "no_action"]

MAX_ACTIONS = 5


class ProposedAction(BaseModel):
    """One step the agent suggests, for the contact the proposal is about."""

    kind: ActionKind = Field(
        description=(
            "create_task: a follow-up task. log_note: a note in the timeline. draft_email: an"
            " email for the salesperson to send (LeadPilot never sends it). move_deal: move a"
            " deal to another stage."
        )
    )
    title: str = Field(
        min_length=1,
        max_length=200,
        description="The task's title, the note's subject or the email's subject.",
    )
    body: str = Field(
        default="", max_length=2000, description="The note's text or the email's body."
    )
    due_in_days: int | None = Field(
        default=None, ge=0, le=60, description="create_task: days from today until it is due."
    )
    deal_id: int | None = Field(
        default=None, description="The deal it moves forward; required for move_deal."
    )
    stage: ProposableStage | None = Field(
        default=None, description="move_deal: the stage to move the deal to."
    )
    reason: str = Field(
        min_length=1, max_length=300, description="Why, from the facts in the record."
    )


class Plan(BaseModel):
    """The agent's proposal: what it noticed, and the actions it suggests."""

    summary: str = Field(
        min_length=1, max_length=600, description="What needs attention, in two sentences."
    )
    actions: list[ProposedAction] = Field(max_length=MAX_ACTIONS)


class CheckedAction(ProposedAction):
    """A proposed action with the rules' verdict: no problem means it can be approved."""

    problem: str | None = None


class ActionResult(BaseModel):
    """What approving one action did."""

    index: int
    kind: ActionKind
    status: Literal["done", "skipped"]
    record: str | None = Field(default=None, description='What it created: "task:12"...')
    detail: str | None = None


class ProposalOut(BaseModel):
    """A proposal as the API, the MCP server and the webhooks show it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: ProposalStatus
    trigger: str
    goal: str | None
    contact_id: int
    deal_id: int | None
    summary: str
    actions: list[CheckedAction]
    results: list[ActionResult] | None
    feedback: str | None
    revisions: int
    model: str
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
