import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from app.actions.claude import ClaudeProposer
from app.actions.graph import build
from app.actions.proposers import OfflineProposer
from app.actions.service import Proposals
from app.actions.setup import from_settings
from app.ai.copilot import CopilotRefused, CopilotUnavailable
from app.config import Settings
from app.routers import proposals as router
from tests.crm_records import kibo


def test_without_a_key_proposals_run_on_offline_rules():
    service, close = from_settings(Settings(database_url="sqlite://", proposal_ttl_hours=5))
    close()

    assert isinstance(service.proposer, OfflineProposer)
    assert isinstance(service.checkpointer, InMemorySaver)
    assert service.ttl.total_seconds() == 5 * 3600


def test_with_a_key_claude_writes_them_and_a_file_database_keeps_the_pauses(tmp_path):
    url = f"sqlite:///{(tmp_path / 'crm.db').as_posix()}"
    settings = Settings(database_url=url, anthropic_api_key="sk-test", llm_model="claude-opus-5-5")

    service, close = from_settings(settings)
    close()

    assert isinstance(service.proposer, ClaudeProposer)
    assert service.proposer.model == "claude-opus-5-5"
    assert isinstance(service.checkpointer, SqliteSaver)


def test_the_app_opens_the_service_once_and_closes_it(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    router.get_settings.cache_clear()
    router.close_proposals()
    try:
        assert router.get_proposals() is router.get_proposals()
        router.close_proposals()
        assert router.get_proposals.cache_info().currsize == 0
    finally:
        router.close_proposals()
        router.get_settings.cache_clear()


@pytest.mark.parametrize(
    ("error", "status"),
    [(CopilotUnavailable("down"), 503), (CopilotRefused("no"), 422)],
)
def test_a_failing_proposer_becomes_a_clean_http_error(client_with, session, error, status):
    class Failing:
        model = "failing"

        def propose(self, request):
            raise error

    crm = kibo(session)
    session.commit()
    saver = InMemorySaver()
    client = client_with()
    client.app.dependency_overrides[router.get_proposals] = lambda: Proposals(
        build(saver), saver, Failing()
    )

    response = client.post("/proposals", json={"contact_id": crm.contact.id})

    assert response.status_code == status
    assert client.get("/proposals").json()["total"] == 0
