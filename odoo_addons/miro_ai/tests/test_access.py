from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import MiroAiCase


@tagged('post_install', '-at_install')
class TestAccess(MiroAiCase):

    def test_a_user_sees_only_their_own_requests(self):
        mine = self.start(self.alice)
        self.start(self.bob)

        self.assertEqual(self.logs.with_user(self.alice).search([]).ids, [mine])

    def test_an_administrator_does_not_see_the_requests_of_others(self):
        self.start(self.alice)

        self.assertFalse(self.logs.with_user(self.env.ref('base.user_admin')).search([]))

    def test_users_cannot_write_the_history_themselves(self):
        log = self.logs.browse(self.start(self.alice)).with_user(self.alice)

        with self.assertRaises(AccessError):
            log.write({'answer': "forged"})
        with self.assertRaises(AccessError):
            self.logs.with_user(self.alice).create({'question': "forged"})

    def test_the_conversations_of_a_user_list_only_their_sessions(self):
        self.logs.browse(self.start(self.alice, session_id="alice")).sudo()._finish("a")
        self.logs.browse(self.start(self.bob, session_id="bob")).sudo()._finish("b")

        sessions = self.logs.with_user(self.alice).get_sessions()

        self.assertEqual([session['session_id'] for session in sessions], ["alice"])
        self.assertFalse(self.logs.with_user(self.alice).get_session_history("bob"))

    def test_the_attached_files_are_private_to_their_user(self):
        self.env['miro.ai.attachment'].with_user(self.alice)._attach("s1", "note.txt", "secret")

        self.assertFalse(self.env['miro.ai.attachment'].with_user(self.bob).search([]))
        self.assertFalse(self.env['miro.ai.attachment'].with_user(self.bob)._conversation_files("s1"))

    def test_only_administrators_read_the_settings_and_their_api_key(self):
        with self.assertRaises(AccessError):
            self.env['miro.ai.settings'].with_user(self.alice).search([])

    def test_only_odoo_administrators_choose_where_the_questions_are_sent(self):
        miro_admin = new_test_user(self.env, login='miro_admin', groups='base.group_user,miro_ai.group_miro_ai_admin')
        settings = self.env['miro.ai.settings'].get_active_settings().with_user(miro_admin)

        settings.request_timeout = 60
        for field in ('inference_host', 'llm_base_url', 'llm_api_key'):
            with self.subTest(field=field), self.assertRaises(AccessError):
                settings.write({field: 'https://elsewhere.example.com'})
        with self.assertRaises(AccessError):
            settings.action_clear_llm_api_key()
        self.assertNotIn('llm_base_url', settings.get_views([(False, 'form')])['views']['form']['arch'])

    def test_the_api_key_is_write_only(self):
        from ..engine.config.runtime import RuntimeConfig

        settings = self.env['miro.ai.settings'].get_active_settings()
        settings.llm_api_key = 'sk-test-write-only'
        settings.invalidate_recordset()

        self.assertFalse(settings.llm_api_key)
        self.assertTrue(settings.llm_api_key_set)
        self.assertEqual(RuntimeConfig.from_settings(settings).llm_api_key, 'sk-test-write-only')
        settings.action_clear_llm_api_key()
        settings.invalidate_recordset()
        self.assertFalse(settings.llm_api_key_set)
