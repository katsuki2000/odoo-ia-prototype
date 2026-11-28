"""Workflow state shared by the LangGraph agent network."""

from typing import TypedDict

from langchain_core.messages import BaseMessage

from core.schemas import AssistantResponse


class RAGState(TypedDict, total=False):
    question: str
    standalone_question: str
    chat_history: list[BaseMessage]
    timing: dict
    retrieved_chunks: list[dict]
    attachment_chunks: list[dict]
    response: AssistantResponse | None
    structured_failed: bool | None
    raw_tool_output: str | None
    source_mode: str
    language: str | None


def standalone_of(state: RAGState) -> str:
    return state.get('standalone_question') or state['question']
