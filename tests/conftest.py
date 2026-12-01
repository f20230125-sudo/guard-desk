"""Every test gets its own empty database, so no test ever touches .local/guard.sqlite."""

import pytest

from guard import db
from guard.config import reset_settings


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 't.sqlite').as_posix()}")
    monkeypatch.setenv("GUARD_DRY_RUN", "1")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GUARD_GITHUB_TOKEN", raising=False)
    # an empty value (not a removed one) so .env cannot fill it back in: tests never call OpenRouter
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    reset_settings()
    db.reset_engine()
    db.init_db()
    yield
    db.reset_engine()
    reset_settings()
