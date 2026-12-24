"""The tools the CRM agent may call: read-only views of the CRM.

None of them writes: the agent can look anything up, but changing a record stays a
decision for a person, through the API. Each tool checks its input before it runs, since
the model writes that input.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.pipeline import Stage
from app.memory.embeddings import Embedder
from app.memory.search import Hit, search
from app.memory.similar import similar_deals
from app.models import Contact, Deal, Task

MAX_DEALS = 50

DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_crm",
        "description": (
            "Search the CRM's memory: every note, email, call and meeting logged, and every"
            " deal. Returns the most relevant passages, which you can cite. Use the words a"
            " salesperson would have written; search again with other words if nothing fits."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to look for."},
                "contact_id": {
                    "type": "integer",
                    "description": "Only this contact's records.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["activity", "deal"],
                    "description": "Only activities (notes, emails, calls) or only deals.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 10},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_contact",
        "description": (
            "A contact's current state: role, company, lead score, deals and open tasks."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"contact_id": {"type": "integer"}},
            "required": ["contact_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_deals",
        "description": "Deals in the pipeline, newest first, filtered by stage or contact.",
        "input_schema": {
            "type": "object",
            "properties": {
                "stage": {"type": "string", "enum": [s.value for s in Stage]},
                "contact_id": {"type": "integer"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "similar_deals",
        "description": (
            "Won and lost deals of other customers that look most like this deal, with the"
            " passages that make them alike. Use it to learn from what happened before."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "deal_id": {"type": "integer"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            "required": ["deal_id"],
            "additionalProperties": False,
        },
    },
]


class SearchInput(BaseModel, extra="forbid"):
    query: str = Field(min_length=1, max_length=300)
    contact_id: int | None = None
    kind: Literal["activity", "deal"] | None = None
    limit: int = Field(default=6, ge=1, le=10)


class ContactInput(BaseModel, extra="forbid"):
    contact_id: int


class DealsInput(BaseModel, extra="forbid"):
    stage: Stage | None = None
    contact_id: int | None = None


class SimilarInput(BaseModel, extra="forbid"):
    deal_id: int
    limit: int = Field(default=3, ge=1, le=5)


@dataclass
class ToolResult:
    content: str | list[dict[str, Any]]
    is_error: bool = False


@dataclass
class Toolbox:
    """Runs the agent's tools, and remembers every passage it showed, the ones it may cite."""

    session: Session
    embedder: Embedder | None = None
    shown: dict[str, Hit] = field(default_factory=dict)

    def run(self, name: str, arguments: object) -> ToolResult:
        try:
            match name:
                case "search_crm":
                    return self._search(SearchInput.model_validate(arguments))
                case "get_contact":
                    return self._contact(ContactInput.model_validate(arguments))
                case "list_deals":
                    return self._deals(DealsInput.model_validate(arguments))
                case "similar_deals":
                    return self._similar(SimilarInput.model_validate(arguments))
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()
            )
            return ToolResult(f"Invalid input for {name}: {problems}", is_error=True)
        return ToolResult(f"Unknown tool {name!r}", is_error=True)

    def _cite(self, hit: Hit, title: str | None = None) -> dict[str, Any]:
        self.shown[hit.source] = hit
        return {
            "type": "search_result",
            "source": hit.source,
            "title": title or hit.title,
            "content": [{"type": "text", "text": hit.text}],
            "citations": {"enabled": True},
        }

    def _search(self, args: SearchInput) -> ToolResult:
        hits = search(
            self.session,
            args.query,
            limit=args.limit,
            contact_id=args.contact_id,
            kind=args.kind,
            embedder=self.embedder,
        ).hits
        if not hits:
            return ToolResult(f"No record matches {args.query!r}.")
        return ToolResult([self._cite(hit) for hit in hits])

    def _contact(self, args: ContactInput) -> ToolResult:
        summary = contact_summary(self.session, args.contact_id)
        if summary is None:
            return ToolResult(f"No contact with id {args.contact_id}.", is_error=True)
        return _json(summary)

    def _deals(self, args: DealsInput) -> ToolResult:
        return _json(list_deals(self.session, args.stage, args.contact_id))

    def _similar(self, args: SimilarInput) -> ToolResult:
        try:
            found = similar_deals(self.session, args.deal_id, args.limit, self.embedder)
        except LookupError:
            return ToolResult(f"No deal with id {args.deal_id}.", is_error=True)
        if not found:
            return ToolResult("No closed deal of another customer to compare with yet.")
        blocks = []
        for deal in found:
            own = Hit(
                f"deal:{deal.deal_id}",
                deal.contact_id,
                deal.title,
                f"{deal.stage.capitalize()} deal '{deal.title}', {deal.amount} EUR."
                f" Alike on: {', '.join(deal.shared_terms) or 'little'}.",
                deal.score,
            )
            blocks.append(self._cite(own, f"Similar {deal.stage} deal: {deal.title}"))
            blocks.extend(self._cite(hit) for hit in deal.evidence)
        return ToolResult(blocks)


def contact_summary(session: Session, contact_id: int) -> dict[str, Any] | None:
    """Where a contact stands today. No email address or phone number: they never leave."""
    contact = session.get(Contact, contact_id)
    if contact is None:
        return None
    deals = session.scalars(select(Deal).where(Deal.contact_id == contact.id))
    tasks = session.scalars(
        select(Task).where(Task.contact_id == contact.id, Task.done_at.is_(None))
    )
    company = contact.company
    return {
        "id": contact.id,
        "name": f"{contact.first_name} {contact.last_name}",
        "role": contact.role,
        "company": company and {"name": company.name, "industry": company.industry},
        "lead_score": contact.score,
        "temperature": (contact.score_details or {}).get("temperature"),
        "last_contacted": contact.last_contacted_at,
        "deals": [deal_summary(d) for d in deals],
        "open_tasks": [{"title": t.title, "due": t.due_date} for t in tasks],
    }


def list_deals(
    session: Session, stage: Stage | None = None, contact_id: int | None = None
) -> list[dict[str, Any]]:
    """Deals, newest first, at most MAX_DEALS."""
    stmt = select(Deal).order_by(Deal.created_at.desc(), Deal.id.desc()).limit(MAX_DEALS)
    if stage is not None:
        stmt = stmt.where(Deal.stage == stage)
    if contact_id is not None:
        stmt = stmt.where(Deal.contact_id == contact_id)
    return [deal_summary(d) for d in session.scalars(stmt)]


def deal_summary(deal: Deal) -> dict[str, Any]:
    return {
        "id": deal.id,
        "title": deal.title,
        "amount_eur": deal.amount,
        "stage": deal.stage,
        "contact_id": deal.contact_id,
        "expected_close": deal.expected_close,
        "closed_at": deal.closed_at,
    }


def _json(value: object) -> ToolResult:
    return ToolResult(json.dumps(value, default=str, ensure_ascii=False))
