from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from engine.core.graph.answer import answer_question
from engine.core.schemas import AssistantResponse
from engine.document_rag.attachments.store import Attachment

ANSWER = "engine.core.graph.answer"


def _ask(history=(), attachments=(), question="how?", source_mode="documents", uid=7):
    return answer_question(question, list(history), list(attachments), source_mode, uid, 3, "fr_FR", "prod_db")


def test_the_graph_receives_the_requester_identity_and_the_route_as_a_plain_string():
    with patch(f"{ANSWER}.query_graph") as graph:
        graph.return_value = AssistantResponse(answer="a", confidence=0.5, route="documents")
        assert _ask().answer == "a"
    arguments = graph.call_args.kwargs
    assert type(arguments["source_mode"]) is str
    assert (arguments["uid"], arguments["company_id"], arguments["company_ids"]) == (7, 3, [3])
    assert (arguments["language"], arguments["db"]) == ("fr_FR", "prod_db")


def test_the_previous_exchanges_reach_the_graph_as_messages_oldest_first():
    with patch(f"{ANSWER}.query_graph") as graph:
        graph.return_value = AssistantResponse(answer="a", confidence=0.5)
        _ask(history=[("first?", "one"), ("second?", "two")])
    history = graph.call_args.kwargs["chat_history"]
    assert [(type(message), message.content) for message in history] == [
        (HumanMessage, "first?"), (AIMessage, "one"), (HumanMessage, "second?"), (AIMessage, "two")]


def test_the_files_attached_to_the_conversation_reach_the_graph():
    with patch(f"{ANSWER}.query_graph") as graph:
        graph.return_value = AssistantResponse(answer="a", confidence=0.5)
        _ask(attachments=[("rules.txt", Attachment(text="first rule"))])
    assert [chunk["document"] for chunk in graph.call_args.kwargs["attachment_chunks"]] == ["first rule"]
