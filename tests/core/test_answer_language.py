"""Every answer is written in the language of the requester's Odoo account, and fixed texts are translated by Odoo."""

from engine.core.graph.graph_nodes import sources_line
from engine.core.messages import (
    NO_SOURCE_ANSWER, NOT_IN_DOCUMENTS_ANSWER, SOURCES_LABEL, answer_language_rule, bound_language, bound_translator,
    translated,
)
from engine.core.schemas import SourceReference
from engine.document_rag.generation.generate_node import generate
from engine.document_rag.generation.prompts import build_rag_messages
from engine.erp_data.agent.prompts import build_orm_agent_messages, build_orm_refusal_prompt


def _french(text):
    return f"FR:{text}"


def test_a_fixed_text_is_kept_outside_odoo_and_translated_when_odoo_binds_a_translator():
    assert translated(NO_SOURCE_ANSWER) == NO_SOURCE_ANSWER
    with bound_translator(_french):
        assert translated(NO_SOURCE_ANSWER) == f"FR:{NO_SOURCE_ANSWER}"


def test_the_answer_language_is_the_bound_odoo_locale_whatever_the_question():
    assert "language of the question" in answer_language_rule()
    with bound_language("de_DE"):
        assert "Odoo locale de_DE" in answer_language_rule()
        assert "whatever the language of the question" in answer_language_rule()


def test_both_branches_impose_the_language_of_the_user():
    with bound_language("fr_FR"):
        rag = build_rag_messages("Which form?", "context")[0].content
        orm = "\n".join(str(message.content) for message in build_orm_agent_messages("How many orders?"))
        refusal = build_orm_refusal_prompt("How many orders?", ["refused"])
    assert all("Odoo locale fr_FR" in text for text in (rag, orm, refusal))


def test_the_fixed_sentences_of_the_documentary_prompt_are_translated():
    with bound_translator(_french):
        rag = build_rag_messages("q", "context")[0].content
    assert f'"FR:{NOT_IN_DOCUMENTS_ANSWER}"' in rag


def test_a_fixed_answer_and_the_sources_label_follow_the_translation():
    with bound_translator(_french):
        response = generate({"question": "q", "retrieved_chunks": [], "chat_history": []})["response"]
        line = sources_line([SourceReference(source="https://drive/x", doc_type="pdf", title="Guide", snippet="")])
    assert response.answer == f"FR:{NO_SOURCE_ANSWER}"
    assert line == f"FR:{SOURCES_LABEL} [Guide](https://drive/x)"
