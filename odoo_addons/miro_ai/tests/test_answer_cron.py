from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import MiroAiCase


@tagged('post_install', '-at_install')
class TestAnswerCron(MiroAiCase):

    def test_a_question_is_recorded_pending_and_wakes_the_answer_cron(self):
        log = self.logs.browse(self.start(self.alice, source_mode="documents", language="fr_FR"))

        self.assertEqual(
            (log.state, log.user_id, log.source_mode, log.language), ('pending', self.alice, 'documents', 'fr_FR'))
        self.assertTrue(self.env['ir.cron.trigger'].search([('cron_id', '=', self.answer_cron.id)]))

    def test_the_cron_answers_under_the_identity_of_the_requester(self):
        log = self.logs.browse(self.start(self.alice, language="fr_FR"))

        with self.answering() as engine:
            self.answer_pending()

        self.assertEqual(
            engine.call_args.args[:8],
            ("how many companies?", [], [], "system", self.alice.id, self.alice.company_id.id, "fr_FR",
             self.env.cr.dbname))
        self.assertEqual(log.state, 'success')
        self.assertEqual(log.answer, "Il y a 4 partenaires.")
        self.assertEqual(log.sources[0]['source'], "a.pdf")
        self.assertEqual(
            log.metadata['verify_link'], {'model': 'res.partner', 'domain': [['is_company', '=', True]]})

    def test_the_answer_is_written_in_the_time_zone_of_the_requester(self):
        self.alice.tz = 'Indian/Antananarivo'
        self.start(self.alice)

        with self.answering() as engine:
            self.answer_pending()

        self.assertEqual(engine.call_args.args[9], 'Indian/Antananarivo')

    def test_the_history_and_the_files_given_to_the_answer_are_those_of_the_requester(self):
        self.env['miro.ai.attachment'].with_user(self.alice)._attach("s1", "note.txt", "alice's note")
        self.env['miro.ai.attachment'].with_user(self.bob)._attach("s1", "other.txt", "bob's note")
        self.logs.browse(self.start(self.bob, question="bob asks")).sudo()._finish("bob's answer")
        self.logs.browse(self.start(self.alice, question="first")).sudo()._finish("first answer")
        self.start(self.alice, question="second")

        with self.answering() as engine:
            self.answer_pending()

        _question, history, attachments = engine.call_args.args[:3]
        self.assertEqual(history, [("first", "first answer")])
        self.assertEqual([name for name, _file in attachments], ["note.txt"])
        self.assertTrue(self.env['miro.ai.attachment'].sudo().search([('name', '=', 'note.txt')]).sent)

    @mute_logger('odoo.addons.miro_ai.models.miro_ai_log')
    def test_a_failed_answer_is_reported_as_unavailable(self):
        log = self.logs.browse(self.start(self.alice))

        with self.answering(side_effect=ConnectionError("inference server down")):
            self.answer_pending()

        self.assertEqual(log.state, 'error')
        self.assertTrue(log.answer.startswith("The assistant is temporarily unavailable"))

    def test_an_answer_the_engine_could_not_produce_is_stored_as_an_error(self):
        from ..engine.core.schemas import AssistantResponse

        log = self.logs.browse(self.start(self.alice))

        with self.answering(side_effect=lambda *args: AssistantResponse(answer="unreachable", confidence=0.0, failed=True)):
            self.answer_pending()

        self.assertEqual((log.state, log.answer), ('error', "unreachable"))

    def test_one_question_per_run_and_the_cron_is_woken_again_while_others_wait(self):
        first, second = self.start(self.alice), self.start(self.bob)
        self.env['ir.cron.trigger'].search([]).unlink()

        with self.answering():
            self.answer_pending()

        self.assertEqual(self.logs.browse([first, second]).mapped('state'), ['success', 'pending'])
        self.assertTrue(self.env['ir.cron.trigger'].search([('cron_id', '=', self.answer_cron.id)]))

    def test_a_question_older_than_the_timeout_is_reported_as_too_slow_and_skipped(self):
        stale, fresh = self.logs.browse([self.start(self.alice), self.start(self.bob)])
        self.env.cr.execute(
            "UPDATE miro_ai_log SET create_date = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(hours=1), stale.id])
        stale.invalidate_recordset()

        with self.answering() as engine:
            self.answer_pending()

        self.assertEqual(stale.state, 'error')
        self.assertTrue(stale.answer.startswith("The server did not answer within"))
        self.assertEqual(fresh.state, 'success')
        self.assertEqual(engine.call_count, 1)

    def test_a_running_question_is_never_answered_twice(self):
        log = self.logs.browse(self.start(self.alice))
        log.sudo().write({'state': 'running'})

        with self.answering() as engine:
            self.answer_pending()

        engine.assert_not_called()
        self.assertEqual(log.state, 'running')

    def test_a_running_question_left_by_a_stopped_worker_is_reported_as_too_slow(self):
        abandoned = self.logs.browse(self.start(self.alice))
        recent = self.logs.browse(self.start(self.bob))
        (abandoned | recent).sudo().write({'state': 'running'})
        self.env.cr.execute(
            "UPDATE miro_ai_log SET create_date = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(hours=1), abandoned.id])
        abandoned.invalidate_recordset()

        with self.answering():
            self.answer_pending()

        self.assertEqual(abandoned.state, 'error')
        self.assertTrue(abandoned.answer.startswith("The server did not answer within"))
        self.assertEqual(recent.state, 'running')
        self.assertFalse(self.logs._queue_is_full(2))

    def test_an_answer_stopped_at_its_deadline_is_reported_as_too_slow(self):
        from ..engine.core.deadline import DeadlineReached, time_left

        log = self.logs.browse(self.start(self.alice))
        seen = []

        def engine(*args):
            seen.append(time_left())
            raise DeadlineReached

        with self.answering(side_effect=engine):
            self.answer_pending()

        self.assertEqual(log.state, 'error')
        self.assertTrue(log.answer.startswith("The server did not answer within"))
        self.assertTrue(0 < seen[0] <= self.env['miro.ai.settings'].get_active_settings().request_timeout)

    def test_an_answer_arriving_after_the_timeout_report_is_dropped(self):
        log = self.logs.browse(self.start(self.alice))
        log.sudo()._finish("too slow", state='error')

        log.sudo()._finish("late answer")

        self.assertEqual((log.state, log.answer), ('error', "too slow"))

    def test_the_queue_is_full_at_the_maximum_of_unfinished_questions(self):
        self.start(self.alice)
        self.assertFalse(self.logs._queue_is_full(2))
        self.logs.browse(self.start(self.bob)).sudo().write({'state': 'running'})
        self.assertTrue(self.logs._queue_is_full(2))

    def test_the_trace_files_are_pruned_with_the_log_retention(self):
        self.env['miro.ai.settings'].get_active_settings().log_retention_days = 3
        target = 'odoo.addons.miro_ai.engine.core.session.reasoning_trace_logger.prune_trace_files'

        with patch(target) as prune:
            self.logs._gc_old_trace_files()

        prune.assert_called_once_with(3)

    def test_the_reasoning_trace_is_off_by_default(self):
        self.assertFalse(self.env['miro.ai.settings'].new({}).reasoning_trace_enabled)


@tagged('post_install', '-at_install')
class TestAnswerLanguage(MiroAiCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # A new database has only English: Odoo ignores the language of a request until it is active.
        cls.env['res.lang']._activate_lang('fr_FR')

    def test_the_fixed_texts_of_the_engine_are_written_in_the_language_of_the_requester(self):
        from ..engine.core.messages import NO_DATA_ANSWER, translated
        from ..engine.core.schemas import AssistantResponse

        log = self.logs.browse(self.start(self.alice, language="fr_FR"))

        with self.answering(side_effect=lambda *args: AssistantResponse(answer=translated(NO_DATA_ANSWER), confidence=0.5)):
            self.answer_pending()

        self.assertEqual(log.answer, "Je n'ai aucune donnée disponible pour répondre à cette question.")

    def test_an_english_user_keeps_the_english_text(self):
        from ..engine.core.messages import NO_DATA_ANSWER

        self.assertEqual(self.logs.with_context(lang='en_US')._translate(NO_DATA_ANSWER), NO_DATA_ANSWER)
