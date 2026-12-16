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
    # Sent on demand to check that a webhook is reachable; nobody subscribes to it.
    PING = "ping"


SUBSCRIBABLE = tuple(e for e in EventType if e is not EventType.PING)
