"""The CRM's memory over HTTP: search it, ask it a question, learn from similar deals."""

from functools import lru_cache
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.ai.copilot import CopilotError
from app.config import get_settings
from app.memory.embeddings import Embedder
from app.memory.index import SyncReport, sync
from app.memory.search import Hit, search
from app.memory.similar import similar_deals
from app.models import Contact, Deal
from app.routers.copilot import copilot_http_error
from app.routers.deps import SessionDep, get_or_404

if TYPE_CHECKING:
    from app.memory.agent import CrmAgent

router = APIRouter(tags=["memory"])


@lru_cache
def get_embedder() -> Embedder | None:
    settings = get_settings()
    if not settings.voyage_api_key:
        return None
    from app.memory.embeddings import VoyageEmbedder

    return VoyageEmbedder(settings.voyage_api_key, settings.embedding_model)


@lru_cache
def get_agent() -> "CrmAgent | None":
    settings = get_settings()
    if not settings.anthropic_api_key:
        return None
    # Imported here: the SDK takes seconds to load, which a keyless instance never needs.
    import anthropic

    from app.memory.agent import CrmAgent

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return CrmAgent(client, model=settings.llm_model, effort=settings.llm_effort)


EmbedderDep = Annotated[Embedder | None, Depends(get_embedder)]
AgentDep = Annotated[Any, Depends(get_agent)]  # a CrmAgent, or None without a key


class Passage(BaseModel):
    source: str = Field(description='The record it comes from: "activity:12" or "deal:3".')
    contact_id: int
    title: str
    text: str
    score: float

    @classmethod
    def of(cls, hit: Hit) -> "Passage":
        return cls(
            source=hit.source,
            contact_id=hit.contact_id,
            title=hit.title,
            text=hit.text,
            score=hit.score,
        )


class SearchOut(BaseModel):
    method: Literal["words", "hybrid"]
    passages: list[Passage]


@router.get("/memory/search")
def search_memory(
    session: SessionDep,
    embedder: EmbedderDep,
    q: Annotated[str, Query(min_length=1, max_length=300)],
    contact_id: int | None = None,
    kind: Literal["activity", "deal"] | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> SearchOut:
    """Notes, emails, calls, meetings and deals that best match `q`, best first."""
    results = search(session, q, limit, contact_id, kind, embedder)
    session.commit()  # the index may have caught up with new records
    return SearchOut(method=results.method, passages=[Passage.of(h) for h in results.hits])


@router.post("/memory/reindex")
def reindex(session: SessionDep, embedder: EmbedderDep) -> SyncReport:
    """Bring the index up to date now, rather than at the next search."""
    report = sync(session, embedder)
    session.commit()
    return report


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    contact_id: int | None = None
    deal_id: int | None = None


class CitationOut(BaseModel):
    number: int
    source: str
    title: str
    cited_text: str


class ToolCallOut(BaseModel):
    name: str
    input: dict[str, object]
    is_error: bool


class AskOut(BaseModel):
    mode: Literal["agent", "offline"]
    answer: str | None = Field(description="Cited answer; none in offline mode.")
    citations: list[CitationOut] = []
    tool_calls: list[ToolCallOut] = []
    passages: list[Passage] = Field(
        default=[], description="Offline mode: the records that best match the question."
    )
    model: str | None = None
    note: str | None = None


OFFLINE_NOTE = (
    "No ANTHROPIC_API_KEY is set, so no answer is written: these are the records that best"
    " match the question. Set the key to get an answer that cites them."
)


@router.post("/ask")
def ask(body: AskIn, session: SessionDep, agent: AgentDep, embedder: EmbedderDep) -> AskOut:
    """Ask the CRM a question in plain language, about one contact, one deal or everything."""
    contact_id = body.contact_id
    if contact_id is not None:
        get_or_404(session, Contact, contact_id)
    if body.deal_id is not None:
        deal = get_or_404(session, Deal, body.deal_id)
        contact_id = contact_id if contact_id is not None else deal.contact_id

    if agent is None:
        hits = search(session, body.question, 5, contact_id, embedder=embedder).hits
        session.commit()
        return AskOut(
            mode="offline", answer=None, passages=[Passage.of(h) for h in hits], note=OFFLINE_NOTE
        )

    try:
        answer = agent.ask(session, body.question, body.contact_id, body.deal_id, embedder)
    except CopilotError as exc:
        raise copilot_http_error(exc) from exc
    finally:
        session.commit()
    return AskOut(
        mode="agent",
        answer=answer.text,
        citations=[CitationOut(**vars(c)) for c in answer.citations],
        tool_calls=[ToolCallOut(**vars(c)) for c in answer.tool_calls],
        model=answer.model,
    )


class SimilarDealOut(BaseModel):
    deal_id: int
    title: str
    stage: str
    amount: int
    contact_id: int
    score: float
    shared_terms: list[str] = Field(description="Words both deals' histories use, rarest first.")
    evidence: list[Passage]


class SimilarOut(BaseModel):
    deal_id: int
    won: int
    lost: int
    similar: list[SimilarDealOut]


@router.get("/deals/{deal_id}/similar")
def similar(
    deal_id: int,
    session: SessionDep,
    embedder: EmbedderDep,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> SimilarOut:
    """Won and lost deals of other customers that look most like this one."""
    get_or_404(session, Deal, deal_id)
    found = similar_deals(session, deal_id, limit, embedder)
    session.commit()
    out = [
        SimilarDealOut(
            deal_id=s.deal_id,
            title=s.title,
            stage=s.stage,
            amount=s.amount,
            contact_id=s.contact_id,
            score=s.score,
            shared_terms=s.shared_terms,
            evidence=[Passage.of(h) for h in s.evidence],
        )
        for s in found
    ]
    return SimilarOut(
        deal_id=deal_id,
        won=sum(s.stage == "won" for s in out),
        lost=sum(s.stage == "lost" for s in out),
        similar=out,
    )
