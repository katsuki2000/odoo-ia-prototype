from unittest.mock import patch

from engine.core.schemas import AssistantResponse
from engine.erp_data.agent.orm_agent_node import orm_agent_loop

NODE = 'engine.erp_data.agent.orm_agent_node'
STANDALONE = 'Combien a-t-on dépensé le mois dernier en achats ?'


def test_erp_agent_plans_and_reads_with_the_standalone_question():
    state = {'question': 'Et le mois dernier ?', 'standalone_question': STANDALONE, 'chat_history': []}
    response = AssistantResponse(answer='a', sources=[], confidence=0.0)
    with patch(f'{NODE}.plan_orm_question', return_value=(None, 0)) as plan, \
            patch(f'{NODE}._run_react') as run, \
            patch(f'{NODE}._build_response', return_value=(response, 0)), \
            patch(f'{NODE}.finish_branch', return_value={}) as finish:
        orm_agent_loop(state)
    assert plan.call_args.args[0] == STANDALONE
    assert run.call_args.args[0] == STANDALONE
    assert finish.call_args.args[3] == 'Et le mois dernier ?'
