import subprocess
import sys

from fastapi.testclient import TestClient

import app.main
from app.config import get_settings
from app.main import create_app


def test_app_starts_without_loading_the_anthropic_sdk():
    # A fresh interpreter: in this test process other tests have already imported the SDK.
    code = "import sys, app.main; print('anthropic' in sys.modules)"

    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "False"


def test_startup_migrates_the_database(monkeypatch):
    calls = []
    monkeypatch.setattr(app.main, "migrate", calls.append)

    with TestClient(create_app()):
        pass

    assert calls == [app.main.engine]


def test_startup_can_leave_migrations_to_a_release_step(monkeypatch):
    calls = []
    monkeypatch.setattr(app.main, "migrate", calls.append)
    monkeypatch.setenv("RUN_MIGRATIONS", "false")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()):
            pass
    finally:
        get_settings.cache_clear()

    assert calls == []
