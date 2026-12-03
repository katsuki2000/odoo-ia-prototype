"""What an endpoint attaches to its own tool calls goes back to it (Gemini 3 thought signatures)."""

from langchain_core.messages import HumanMessage, ToolMessage

from engine.core.llm import TOOL_CALL_EXTRAS, get_chat_llm

SIGNATURE = {"extra_content": {"google": {"thought_signature": "SIG"}}}


def _response(*calls):
    return {"id": "r", "object": "chat.completion", "created": 0, "model": "m", "choices": [{
        "index": 0, "finish_reason": "tool_calls",
        "message": {"role": "assistant", "content": None, "tool_calls": list(calls)}}]}


def _call(call_id, **extra):
    return {"id": call_id, "type": "function", "function": {"name": "name_search", "arguments": "{}"}, **extra}


def _client():
    return get_chat_llm(temperature=0.0)


def test_the_extra_keys_of_a_tool_call_are_kept_with_the_message_and_sent_back_unchanged(monkeypatch):
    monkeypatch.setattr("engine.core.llm.llm_url", lambda default: "http://endpoint/v1")
    llm = _client()
    message = llm._create_chat_result(_response(_call("c1", **SIGNATURE), _call("c2"))).generations[0].message

    payload = llm._get_request_payload([HumanMessage("q"), message, ToolMessage("a", tool_call_id="c1"),
                                        ToolMessage("b", tool_call_id="c2")])

    first, second = payload["messages"][1]["tool_calls"]
    assert first["extra_content"] == SIGNATURE["extra_content"]
    assert "extra_content" not in second
    assert TOOL_CALL_EXTRAS not in payload["messages"][1]


def test_a_standard_response_is_sent_back_as_before(monkeypatch):
    monkeypatch.setattr("engine.core.llm.llm_url", lambda default: "http://endpoint/v1")
    llm = _client()
    message = llm._create_chat_result(_response(_call("c1"))).generations[0].message

    assert TOOL_CALL_EXTRAS not in message.additional_kwargs
    assert set(llm._get_request_payload([message])["messages"][0]["tool_calls"][0]) == {"type", "id", "function"}
