"""The events LeadPilot publishes to webhooks, such as an n8n workflow."""

from enum import StrEnum


class EventType(StrEnum):
    CONTACT_CREATED = "contact.created"
    # Every new copilot score, and separately the moment a lead turns hot.
    CONTACT_SCORED = "contact.scored"
    CONTACT_BECAME_HOT = "contact.became_hot"
    DEAL_CREATED = "deal.created"
    DEAL_STAGE_CHANGED = "deal.stage_changed"
    DEAL_WON = "deal.won"
    DEAL_LOST = "deal.lost"
    TASK_CREATED = "task.created"
    TASK_COMPLETED = "task.completed"
    # A lead that came in through POST /intake/leads, new contact or not.
    LEAD_RECEIVED = "lead.received"
    # The agent proposed actions for a person to review, and a person approved some.
    PROPOSAL_CREATED = "proposal.created"
    PROPOSAL_EXECUTED = "proposal.executed"
    # Sent on demand to check that a webhook is reachable; nobody subscribes to it.
    PING = "ping"


SUBSCRIBABLE = tuple(e for e in EventType if e is not EventType.PING)


DESCRIPTIONS: dict[EventType, str] = {
    EventType.CONTACT_CREATED: "A contact is added, by hand or through intake",
    EventType.CONTACT_SCORED: "The copilot scored a contact",
    EventType.CONTACT_BECAME_HOT: "A score turned hot; not sent again while it stays hot",
    EventType.DEAL_CREATED: "A deal is added",
    EventType.DEAL_STAGE_CHANGED: "A deal moved to another stage, won and lost included",
    EventType.DEAL_WON: "A deal is won",
    EventType.DEAL_LOST: "A deal is lost",
    EventType.TASK_CREATED: "A follow-up task is added",
    EventType.TASK_COMPLETED: "A task is done, the first time it is completed",
    EventType.LEAD_RECEIVED: "A lead came in through POST /intake/leads",
    EventType.PROPOSAL_CREATED: "The agent proposed actions that wait for a person's review",
    EventType.PROPOSAL_EXECUTED: "A person approved a proposal and its actions ran",
    EventType.PING: "A test sent with POST /webhooks/{id}/ping",
}
