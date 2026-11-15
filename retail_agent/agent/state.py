"""LangGraph working state and reducers."""

import operator
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    product_id: str
    thread_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    trace: Annotated[list[dict], operator.add]
    context: dict
    retrieval: dict
    rules: dict
    tool_rounds: int
    repairs: int
    proposal: dict
    validation: dict
    result: dict
    status: str
    error: str
    feedback_input: dict
    feedback: dict
    feedback_errors: list[str]
    feedback_attempts: int
    final_decision: dict
    final_validation: dict
    saved_episode_id: str
