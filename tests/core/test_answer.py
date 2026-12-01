from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from engine.core.graph.answer import answer_question
from engine.core.schemas import AssistantResponse
from engine.core.session import session_store
from engine.document_rag.attachments import store
from engine.document_rag.attachments.store import Attachment

ANSWER = "engine.core.graph.answer"


def _ask(question="how?", session_id="s1", source_mode="documents", uid=7):
    return answer_question(question, session_id, source_mode, uid, 3, "fr_FR", "prod_db")


def test_the_graph_receives_the_requester_identity_and_the_route_as_a_plain_string():
    with patch(f"{ANSWER}.query_graph") as graph:
        graph.return_value = AssistantResponse(answer="a", confidence=0.5, route="documents")
        assert _ask().answer == "a"
    arguments = graph.call_args.kwargs
    assert type(arguments["source_mode"]) is str
    assert (arguments["uid"], arguments["company_id"], arguments["company_ids"]) == (7, 3, [3])
    assert (arguments["language"], arguments["db"]) == ("fr_FR", "prod_db")


def test_the_exchange_is_kept_in_the_conversation_of_its_owner():
    session_store._SESSIONS.clear()
    with patch(f"{ANSWER}.query_graph", return_value=AssistantResponse(answer="a", confidence=0.5)):
        _ask()
    history = session_store.get_session("s1", owner_uid=7)
    assert [type(message) for message in history] == [HumanMessage, AIMessage]
    assert session_store.get_session("s1", owner_uid=8) == []


def test_the_files_attached_to_the_conversation_reach_the_graph():
    store._ATTACHMENTS.clear()
    store.add_attachment("s1", "rules.txt", Attachment(text="first rule"), owner_uid=7)
    with patch(f"{ANSWER}.query_graph") as graph:
        graph.return_value = AssistantResponse(answer="a", confidence=0.5)
        _ask()
    assert [chunk["document"] for chunk in graph.call_args.kwargs["attachment_chunks"]] == ["first rule"]
    assert [item.is_new for item in store._ATTACHMENTS[(7, "s1")].values()] == [False]
    store._ATTACHMENTS.clear()
