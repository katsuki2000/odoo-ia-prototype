from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged

from .common import ANSWER_QUESTION, engine_response


@tagged('post_install', '-at_install')
class TestController(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice = new_test_user(cls.env, login='miro_http_alice', password='miro_http_alice_pw')
        cls.bob = new_test_user(cls.env, login='miro_http_bob', password='miro_http_bob_pw')

    def _answer_pending(self):
        with patch(ANSWER_QUESTION, side_effect=lambda *args: engine_response()):
            self.env['miro.ai.log'].with_user(self.env.ref('base.user_root'))._cron_answer_pending()

    def test_a_question_is_asked_answered_by_the_cron_then_polled(self):
        self.authenticate('miro_http_alice', 'miro_http_alice_pw')
        started = self.make_jsonrpc_request('/miro_ai/ask', {
            'question': "how many companies?", 'session_id': "s1", 'source_mode': "system"})

        self.assertEqual(self.make_jsonrpc_request('/miro_ai/ask_result', {'job_id': started['job_id']}),
                         {'status': 'pending'})
        self._answer_pending()
        payload = self.make_jsonrpc_request('/miro_ai/ask_result', {'job_id': started['job_id']})

        self.assertEqual(payload['answer'], "Il y a 4 partenaires.")
        self.assertEqual(payload['status'], 'success')
        self.assertEqual(payload['session_id'], "s1")
        self.assertEqual(payload['verify_link']['model'], 'res.partner')
        self.assertEqual(payload['verify_link']['domain'], [['is_company', '=', True]])
        self.assertTrue(payload['verify_link']['label'])
        history = self.make_jsonrpc_request('/miro_ai/history', {'session_id': "s1"})
        self.assertEqual([turn['question'] for turn in history], ["how many companies?"])

    def test_the_answer_of_another_user_looks_unknown(self):
        self.authenticate('miro_http_alice', 'miro_http_alice_pw')
        started = self.make_jsonrpc_request('/miro_ai/ask', {
            'question': "mine", 'session_id': "s1", 'source_mode': "system"})
        self._answer_pending()

        self.authenticate('miro_http_bob', 'miro_http_bob_pw')
        result = self.make_jsonrpc_request('/miro_ai/ask_result', {'job_id': started['job_id']})

        self.assertTrue(result['answer'].startswith("This answer is no longer available"))
        self.assertFalse(self.make_jsonrpc_request('/miro_ai/history', {'session_id': "s1"}))

    def test_an_unknown_source_is_refused_without_recording_the_question(self):
        self.authenticate('miro_http_alice', 'miro_http_alice_pw')

        result = self.make_jsonrpc_request('/miro_ai/ask', {'question': "q", 'source_mode': "other"})

        self.assertEqual(result, {'status': 'error', 'answer': "Please choose a source.", 'sources': []})
        self.assertFalse(self.env['miro.ai.log'].sudo().search([('question', '=', "q")]))
