"""Who writes a proposal: Claude, or a few offline rules when no API key is set."""

from dataclasses import dataclass
from datetime import UTC
from typing import Protocol

from app.actions.schemas import Plan, ProposedAction
from app.ai.context import ContactContext
from app.domain.pipeline import CLOSED_STAGES, Stage
from app.models import Deal

OFFLINE_MODEL = "offline-rules"
QUIET_DAYS = 7  # an open deal with no contact for this long needs a nudge


@dataclass(frozen=True)
class Request:
    """What a proposal is for: a contact's record, maybe one deal, and why it was asked."""

    ctx: ContactContext
    deal: Deal | None = None
    goal: str | None = None
    # When a person asked for another try: what they said, and the plan they turned down.
    feedback: str | None = None
    previous: Plan | None = None


class Proposer(Protocol):
    model: str

    def propose(self, request: Request) -> Plan: ...


def days_since_contact(ctx: ContactContext) -> int | None:
    if not ctx.activities:
        return None
    last = ctx.activities[0].occurred_at
    last = last.replace(tzinfo=UTC) if last.tzinfo is None else last
    return (ctx.now - last).days


class OfflineProposer:
    """Transparent rules: follow up on a quiet deal, fix a close date that has passed."""

    model = OFFLINE_MODEL

    def propose(self, request: Request) -> Plan:
        if request.feedback is not None and request.previous is not None:
            # Rules can't read feedback: say so rather than pretend to have used it.
            return Plan(
                summary=(
                    "The offline rules can't take feedback into account, so the actions are"
                    " the same. Set ANTHROPIC_API_KEY for a proposal that does."
                ),
                actions=request.previous.actions,
            )

        ctx = request.ctx
        first = ctx.contact.first_name
        quiet = days_since_contact(ctx)
        deals = [request.deal] if request.deal is not None else ctx.deals
        open_deals = [d for d in deals if Stage(d.stage) not in CLOSED_STAGES]
        actions: list[ProposedAction] = []
        notes: list[str] = []

        if quiet is None:
            notes.append(f"Nothing is logged with {first} yet.")
            actions.append(
                ProposedAction(
                    kind="create_task",
                    title=f"First call with {first}",
                    due_in_days=1,
                    deal_id=open_deals[0].id if open_deals else None,
                    reason="No interaction logged yet.",
                )
            )
        for deal in open_deals:
            if quiet is not None and quiet >= QUIET_DAYS:
                notes.append(
                    f"No contact for {quiet} days while '{deal.title}' is in {deal.stage}."
                )
                actions += _follow_up(first, deal, quiet)
            if deal.expected_close is not None and deal.expected_close < ctx.now.date():
                notes.append(f"'{deal.title}' was expected to close on {deal.expected_close}.")
                actions.append(
                    ProposedAction(
                        kind="create_task",
                        title=f"Update the expected close date of {deal.title}",
                        due_in_days=0,
                        deal_id=deal.id,
                        reason=f"The expected close date, {deal.expected_close}, has passed.",
                    )
                )

        if not actions:
            when = "never" if quiet is None else f"{quiet} days ago"
            return Plan(summary=f"Nothing needs attention: last contact {when}.", actions=[])
        return Plan(summary=" ".join(notes)[:600], actions=actions[:5])


def _follow_up(first: str, deal: Deal, quiet: int) -> list[ProposedAction]:
    reason = f"No contact for {quiet} days while the deal is in {deal.stage}."
    return [
        ProposedAction(
            kind="create_task",
            title=f"Follow up on {deal.title}",
            due_in_days=1,
            deal_id=deal.id,
            reason=reason,
        ),
        ProposedAction(
            kind="draft_email",
            title=f"Following up on {deal.title}",
            body=(
                f"Hi {first},\n\nI wanted to follow up on {deal.title}. Is anything still"
                " missing on your side to move forward? Happy to set up a short call this"
                " week.\n\nBest regards"
            ),
            deal_id=deal.id,
            reason=reason,
        ),
    ]
