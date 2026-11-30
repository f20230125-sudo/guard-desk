"""Spike 1: does a Gemini tool-calling agent survive several sequential tool calls?

Gemini 3 can reject a follow-up turn with "thought signature is not valid" when the
signatures from an earlier tool call are not sent back. This runs a small agent that
must call three tools in order, then reports what happened. The key is read from
Backroom's .env into this process only; it is never printed.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI


def load_key() -> None:
    for line in Path("D:/claude-workspace/backroom/.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("GEMINI_API_KEY="):
            os.environ["GOOGLE_API_KEY"] = line.split("=", 1)[1].strip().strip('"')
            return
    sys.exit("no GEMINI_API_KEY in backroom/.env")


@tool
def resolved_version(package: str) -> str:
    """Return the version of an npm package that the project's lockfile resolves to."""
    return {"next": "16.3.8", "react": "19.2.8"}.get(package, "not installed")


@tool
def advisories_for(package: str, version: str) -> str:
    """List known security advisories (id, severity, patched version) for a package version."""
    if package == "next" and version == "16.3.8":
        return "GHSA-2464-fhr4-w9xw critical, patched in 16.4.1 (Image Optimization API, SVG)"
    return "none"


@tool
def read_config(path: str) -> str:
    """Read a configuration file from the repository."""
    if path.endswith("next.config.ts"):
        return "export default { output: 'export', images: { unoptimized: true } }"
    return "file not found"


def main() -> None:
    load_key()
    model_name = sys.argv[1] if len(sys.argv) > 1 else "gemini-3.5-flash"
    effort = sys.argv[2] if len(sys.argv) > 2 else None
    llm = ChatGoogleGenerativeAI(model=model_name, temperature=0, reasoning_effort=effort, max_retries=1, timeout=90)
    agent = create_agent(
        model=llm,
        tools=[resolved_version, advisories_for, read_config],
        system_prompt=(
            "You check whether a web project is exposed to a dependency advisory. "
            "Use the tools one at a time: first the resolved version, then its advisories, "
            "then read next.config.ts. Finish with one sentence: affected or not affected, and why."
        ),
    )
    t0 = time.time()
    result = agent.invoke({"messages": [{"role": "user", "content": "Is footnote/web exposed through the next package?"}]})
    msgs = result["messages"]
    calls = [tc["name"] for m in msgs for tc in (getattr(m, "tool_calls", None) or [])]
    print(f"model={model_name} seconds={time.time() - t0:.1f} messages={len(msgs)} tool_calls={calls}")
    print("final:", msgs[-1].content if isinstance(msgs[-1].content, str) else msgs[-1].content)


if __name__ == "__main__":
    main()
