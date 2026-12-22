from datetime import date, datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.domain.events import EventType
from app.domain.pipeline import Stage
from app.domain.tasks import DueStatus

ActivityKind = Literal["note", "call", "email", "meeting"]
CompanySize = Literal["1-10", "11-50", "51-200", "201-1000", "1000+"]


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    domain: str | None = Field(default=None, max_length=253, examples=["acme.example.com"])
    industry: str | None = Field(default=None, max_length=100)
    size: CompanySize | None = None


class CompanyOut(CompanyIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class ContactIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    role: str | None = Field(default=None, max_length=120, examples=["Head of Sales"])
    company_id: int | None = None


class ContactOut(ContactIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    last_contacted_at: datetime | None
    score: int | None = None
    scored_at: datetime | None = None


class DealIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    amount: int = Field(ge=0, description="Estimated value in euros")
    contact_id: int
    expected_close: date | None = None


class DealOut(DealIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    stage: Stage
    created_at: datetime
    closed_at: datetime | None


class StageChange(BaseModel):
    stage: Stage


class PipelineStage(BaseModel):
    stage: Stage
    deals: int
    amount: int


class ActivityIn(BaseModel):
    kind: ActivityKind
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=10_000)
    occurred_at: AwareDatetime | None = Field(
        default=None, description="When it happened; defaults to now"
    )


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    contact_id: int
    kind: ActivityKind
    subject: str
    body: str
    occurred_at: datetime


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200, examples=["Send the security questionnaire"])
    due_date: date | None = Field(default=None, description="No date: the task is for someday")
    deal_id: int | None = Field(default=None, description="A deal of the same contact")


class TaskOut(TaskIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    contact_id: int
    status: DueStatus
    done_at: datetime | None
    created_at: datetime


class Snooze(BaseModel):
    days: int = Field(ge=1, le=90, description="How many days to push the task back")


DeliveryStatus = Literal["pending", "delivered", "failed"]


class WebhookIn(BaseModel):
    url: str = Field(max_length=2000, examples=["https://n8n.example.com/webhook/leadpilot"])
    events: list[EventType] = Field(min_length=1, examples=[["contact.became_hot"]])
    description: str = Field(default="", max_length=200, examples=["Hot leads to Slack"])
    active: bool = True

    @field_validator("events")
    @classmethod
    def _subscribable(cls, events: list[EventType]) -> list[EventType]:
        if EventType.PING in events:
            raise ValueError("ping is sent on demand and cannot be subscribed to")
        return list(dict.fromkeys(events))  # without duplicates, in the given order


class WebhookOut(WebhookIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class WebhookCreated(WebhookOut):
    secret: str = Field(description="Signs every delivery. Shown only now and after a rotation")


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subscription_id: int
    event_id: str
    event: str
    status: DeliveryStatus
    attempts: int
    next_attempt_at: datetime
    last_status_code: int | None
    last_error: str | None
    created_at: datetime
    delivered_at: datetime | None


class LeadIn(BaseModel):
    """A lead from a form or an automation, such as an n8n workflow."""

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    role: str | None = Field(default=None, max_length=120)
    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    company_domain: str | None = Field(default=None, max_length=253, examples=["acme.example.com"])
    message: str = Field(default="", max_length=5000, description="What the lead wrote")
    source: str = Field(
        default="form", min_length=1, max_length=50, examples=["website", "typeform"]
    )
    website: str = Field(
        default="",
        max_length=500,
        description="Leave empty. A field hidden from people on the form: only bots fill it in",
    )


class LeadReceived(BaseModel):
    contact: ContactOut
    created: bool = Field(description="false: the email matched an existing contact")
    activity_id: int | None = Field(description="The note holding the message, if any")


class DeliveryDetail(DeliveryOut):
    payload: dict[str, Any] = Field(description="Exactly what was, or will be, sent")
