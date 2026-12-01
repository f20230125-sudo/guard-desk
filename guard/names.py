"""The agents' display names, and older log lines shown with the current ones."""

from __future__ import annotations

import re
from typing import Any

NAMES = {"warden": "Warden", "scout": "Scout", "trace": "Vera", "mend": "Mend", "herald": "Iris"}
_OLD = {"Trace": "Vera", "Herald": "Iris"}
_OLD_RE = re.compile(r"\b(Trace|Herald)\b")
# the fields that hold the desk's own sentences (not code, paths or advisory text)
TEXT_KEYS = {"text", "title", "summary", "headline", "goal", "reason", "question", "note", "detail", "body", "error"}


def name(agent: str) -> str:
    return NAMES.get(agent, agent.capitalize() if agent else "Desk")


def current(text: str) -> str:
    """A sentence written before the rename, with today's names."""
    return _OLD_RE.sub(lambda m: _OLD[m.group(1)], text) if text else text


def current_in(value: Any, key: str | None = None) -> Any:
    """The same, through a JSON-like structure, for the text fields only."""
    if isinstance(value, dict):
        return {k: current_in(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [current_in(v, key) for v in value]
    if isinstance(value, str) and key in TEXT_KEYS:
        return current(value)
    return value
