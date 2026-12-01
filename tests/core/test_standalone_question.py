from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from engine.core.graph.standalone_question import standalone_question

MODULE = 'engine.core.graph.standalone_question'
HISTORY = [HumanMessage(content='Quel est le total du bon BC-2025-00142 ?'), AIMessage(content='39 600 000 Ar TTC.')]
FOLLOW_UP = 'Et à quelle tranche d\'approbation relève-t-il ?'


def test_first_question_is_searched_as_is_without_calling_the_model():
    with patch(f'{MODULE}.get_chat_llm') as build_llm:
        assert standalone_question('Quelle est la procédure achats ?', []) == 'Quelle est la procédure achats ?'
    build_llm.assert_not_called()


def test_follow_up_is_rewritten_from_the_history():
    rewritten = AIMessage(content=' Quelle tranche d\'approbation pour le bon BC-2025-00142 ? ')
    with patch(f'{MODULE}.get_chat_llm'), patch(f'{MODULE}.invoke_llm', return_value=rewritten) as invoke:
        result = standalone_question(FOLLOW_UP, HISTORY)
    assert result == 'Quelle tranche d\'approbation pour le bon BC-2025-00142 ?'
    messages = invoke.call_args.args[1]
    assert messages[1:3] == HISTORY
    assert messages[-1].content == FOLLOW_UP


def test_model_failure_falls_back_to_the_original_question():
    with patch(f'{MODULE}.get_chat_llm'), patch(f'{MODULE}.invoke_llm', side_effect=RuntimeError('server down')):
        assert standalone_question(FOLLOW_UP, HISTORY) == FOLLOW_UP


def test_empty_rewrite_falls_back_to_the_original_question():
    with patch(f'{MODULE}.get_chat_llm'), patch(f'{MODULE}.invoke_llm', return_value=AIMessage(content='  ')):
        assert standalone_question(FOLLOW_UP, HISTORY) == FOLLOW_UP
