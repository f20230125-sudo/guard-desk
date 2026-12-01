"""Settings, read once from the environment.

Locally a `.env` file at the repository root is read too (values already in the
environment win). Nothing here prints a secret; `public_status()` only says whether
each key is present.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"


def _load_dotenv() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if value and key not in os.environ:
            os.environ[key] = value


def _flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    google_api_key: str | None
    groq_api_key: str | None
    openrouter_api_key: str | None
    github_token: str | None
    owner_passcode: str | None
    session_secret: str
    # Models: the coordinator and the analyst think harder; the others are quick.
    model_smart: str = "gemini-3.5-flash"
    model_fast: str = "gemini-3.5-flash-lite"
    model_spare: str = "gemini-3.1-flash-lite"
    groq_models: tuple[str, ...] = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")
    # OpenRouter's free router: picks a free model that supports what the request needs (tool calls)
    openrouter_model: str = "openrouter/free"
    embed_model: str = "gemini-embedding-001"
    embed_dim: int = 768
    # Where scheduled and long work runs, and the repository that holds verify.yml.
    guard_repo: str = "f20230125-sudo/guard-desk"
    github_owner: str = "f20230125-sudo"
    # Safety switches.
    dry_run: bool = True
    replay_only: bool = False
    # Budgets for one run of the graph.
    max_llm_calls: int = 200  # six Vera analyses (about 16 calls each) plus fixes, reviews and plans
    max_replans: int = 3
    max_tool_calls: int = 120
    faults: frozenset[str] = field(default_factory=frozenset)

    def public_status(self) -> dict[str, object]:
        return {
            "database": "postgres" if self.database_url.startswith("postgres") else "sqlite",
            "gemini": bool(self.google_api_key),
            "groq": bool(self.groq_api_key),
            "openrouter": bool(self.openrouter_api_key),
            "github_token": bool(self.github_token),
            "owner_passcode": bool(self.owner_passcode),
            "dry_run": self.dry_run,
            "replay_only": self.replay_only,
            "faults": sorted(self.faults),
        }


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
    if url:
        # SQLAlchemy wants the psycopg 3 driver named explicitly.
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://") :]
        return url
    LOCAL.mkdir(exist_ok=True)
    return f"sqlite:///{(LOCAL / 'guard.sqlite').as_posix()}"


@lru_cache(maxsize=1)
def settings() -> Settings:
    _load_dotenv()
    faults = frozenset(f.strip() for f in os.environ.get("GUARD_FAULTS", "").split(",") if f.strip())
    return Settings(
        database_url=_database_url(),
        google_api_key=os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"),
        groq_api_key=os.environ.get("GROQ_API_KEY"),
        openrouter_api_key=os.environ.get("OPENROUTER_API_KEY"),
        openrouter_model=os.environ.get("OPENROUTER_MODEL") or "openrouter/free",
        github_token=os.environ.get("GITHUB_TOKEN") or os.environ.get("GUARD_GITHUB_TOKEN"),
        owner_passcode=os.environ.get("OWNER_PASSCODE"),
        session_secret=os.environ.get("SESSION_SECRET") or os.environ.get("OWNER_PASSCODE") or "dev-only-secret",
        dry_run=_flag("GUARD_DRY_RUN", True),
        replay_only=_flag("GUARD_REPLAY_ONLY", False),
        max_llm_calls=int(os.environ.get("GUARD_MAX_LLM_CALLS") or 200),
        faults=faults,
    )


def reset_settings() -> None:
    """Tests change the environment; this makes the next `settings()` read it again."""
    settings.cache_clear()
