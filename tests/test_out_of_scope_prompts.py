"""Prompts carry the out-of-scope refusal in the language of the user and the absent-concept rule."""

from engine.core.messages import OUT_OF_SCOPE_ANSWER, bound_translator
from engine.document_rag.generation.prompts import DOCUMENTARY_RAG_SYSTEM_PROMPT, build_rag_messages
from engine.erp_data.agent.prompts import NO_READ_REMINDER, ORM_AGENT_SYSTEM_PROMPT, build_orm_agent_messages
from engine.erp_data.tools.langchain_tools import NO_MODEL_HINT


def _french(text):
    return f"FR:{text}"


def test_both_branches_give_the_out_of_scope_refusal_translated_for_the_user():
    with bound_translator(_french):
        orm = "\n".join(str(message.content) for message in build_orm_agent_messages("q"))
        rag = build_rag_messages("q", "context")[0].content
    assert f"FR:{OUT_OF_SCOPE_ANSWER}" in orm and f"FR:{OUT_OF_SCOPE_ANSWER}" in rag
    assert "{out_of_scope_answer}" in DOCUMENTARY_RAG_SYSTEM_PROMPT


def test_a_concept_without_model_is_reported_as_unavailable_in_the_three_texts():
    assert "does not replace it" in ORM_AGENT_SYSTEM_PROMPT
    assert "not available" in NO_READ_REMINDER
    assert "not available to the requester" in NO_MODEL_HINT


def test_absence_is_concluded_only_after_fields_and_a_shorter_word_were_tried():
    assert "a field of the model that the question names as its subject" in ORM_AGENT_SYSTEM_PROMPT
    assert "never of a model found through a word of the concept" in ORM_AGENT_SYSTEM_PROMPT
    assert "(its root)" in ORM_AGENT_SYSTEM_PROMPT
    assert "no model or field" in NO_READ_REMINDER
    assert "field of the model the question names" in NO_MODEL_HINT
    assert "shorter root word" in NO_MODEL_HINT


def test_the_no_read_reminder_asks_for_an_answer_without_comment_on_its_instructions():
    assert "Do not comment on these instructions" in NO_READ_REMINDER
