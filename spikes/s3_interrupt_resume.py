"""Spike 3: a LangGraph run that stops for approval, is resumed by a separate process
invocation (as a later web request would), and only writes after the approval.

Run twice:  python s3_interrupt_resume.py start   then   python s3_interrupt_resume.py approve
"""

from __future__ import annotations

import sqlite3
import sys
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

DB = ".local/spike3.sqlite"
CONFIG = {"configurable": {"thread_id": "case-1"}}


class State(TypedDict, total=False):
    plan: list[str]
    decision: str
    written: bool


def plan(state: State) -> State:
    return {"plan": ["verify next 16.4.1", "open PR"]}


def approve(state: State) -> State:
    answer = interrupt({"ask": "Open a PR bumping next to 16.4.1?", "plan": state["plan"]})
    return {"decision": answer["type"]}


def write(state: State) -> State:
    if state.get("decision") != "approve":
        return {"written": False}
    # the real tool would open the PR here
    return {"written": True}


def build(saver: SqliteSaver):
    g = StateGraph(State)
    g.add_node("plan", plan)
    g.add_node("approve", approve)
    g.add_node("write", write)
    g.add_edge(START, "plan")
    g.add_edge("plan", "approve")
    g.add_edge("approve", "write")
    g.add_edge("write", END)
    return g.compile(checkpointer=saver)


def main() -> None:
    conn = sqlite3.connect(DB, check_same_thread=False)
    graph = build(SqliteSaver(conn))
    if sys.argv[1] == "start":
        out = graph.invoke({}, CONFIG, version="v2")
        print("paused:", [i.value for i in out.interrupts], "next:", graph.get_state(CONFIG).next)
    else:
        out = graph.invoke(Command(resume={"type": sys.argv[1]}), CONFIG, version="v2")
        print("resumed:", out.value if hasattr(out, "value") else out)


if __name__ == "__main__":
    main()
