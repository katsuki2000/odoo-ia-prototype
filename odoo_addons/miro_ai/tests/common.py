"""Shared setup of the Odoo tests: two internal users and an engine answer that never calls a model."""
from contextlib import contextmanager
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user

from ..engine.core.evidence import EvidenceSourceType, make_evidence
from ..engine.core.schemas import AssistantResponse, SourceReference

ANSWER_QUESTION = 'odoo.addons.miro_ai.engine.core.graph.answer.answer_question'


def engine_response(answer="Il y a 4 partenaires."):
    read = make_evidence(
        EvidenceSourceType.ORM, "4 partners", "orm_runtime.search_count",
        scope={"method": "search_count", "model": "res.partner",
               "request": {"model": "res.partner", "domain": [["is_company", "=", True]]}})
    return AssistantResponse(
        answer=answer, confidence=0.9, route="system", evidence_dossier=[read],
        sources=[SourceReference(source="a.pdf", doc_type="pdf", title="a", snippet="s")])


class MiroAiCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice = new_test_user(cls.env, login='miro_alice', password='miro_alice_pw')
        cls.bob = new_test_user(cls.env, login='miro_bob', password='miro_bob_pw')
        cls.logs = cls.env['miro.ai.log']
        cls.answer_cron = cls.env.ref('miro_ai.cron_miro_ai_answer')

    @contextmanager
    def answering(self, side_effect=None):
        with patch(ANSWER_QUESTION, side_effect=side_effect or (lambda *args: engine_response())) as engine:
            yield engine

    def start(self, user, question="how many companies?", session_id="s1", source_mode="system", language="en_US"):
        return self.logs.with_user(user)._start(question, session_id, user.company_id.id, source_mode, language)

    def answer_pending(self):
        self.logs.with_user(self.env.ref('base.user_root'))._cron_answer_pending()
