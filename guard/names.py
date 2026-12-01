"""The agents' display names."""

from __future__ import annotations

NAMES = {"warden": "Warden", "scout": "Scout", "vera": "Vera", "mend": "Mend", "iris": "Iris"}


def name(agent: str) -> str:
    return NAMES.get(agent, agent.capitalize() if agent else "Desk")
