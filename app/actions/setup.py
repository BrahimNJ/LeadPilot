"""Build the proposals service from the settings: checkpointer, proposer, limits."""

from datetime import timedelta

from app.actions.checkpoints import Close, open_checkpointer
from app.actions.graph import build
from app.actions.proposers import OfflineProposer, Proposer
from app.actions.service import Proposals
from app.config import Settings


def from_settings(settings: Settings) -> tuple[Proposals, Close]:
    """The service, and how to close its checkpointer when the app stops."""
    checkpointer, close = open_checkpointer(settings.database_url)
    service = Proposals(
        graph=build(checkpointer),
        checkpointer=checkpointer,
        proposer=_proposer(settings),
        ttl=timedelta(hours=settings.proposal_ttl_hours),
        max_revisions=settings.proposal_max_revisions,
    )
    return service, close


def _proposer(settings: Settings) -> Proposer:
    if not settings.anthropic_api_key:
        return OfflineProposer()
    # Imported here: the SDK takes seconds to load, which a keyless instance never needs.
    import anthropic

    from app.actions.claude import ClaudeProposer

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return ClaudeProposer(client, model=settings.llm_model, effort=settings.llm_effort)
