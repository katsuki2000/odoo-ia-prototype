import importlib
import importlib.machinery
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ADDON = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai"


class _Log:
    """One request of the history, with the behaviour of `miro.ai.log` the controller relies on."""

    def __init__(self, uid, question, session_id, company_id, source_mode, language):
        self.uid, self.question, self.session_id = uid, question, session_id
        self.company_id, self.source_mode, self.language = company_id, source_mode, language
        self.state, self.answer, self.sources, self.metadata, self.elapsed = "pending", None, None, None, 5

    def _finish(self, answer, sources=None, metadata=None, state="success"):
        if self.state in ("pending", "running"):
            self.answer, self.sources, self.metadata, self.state = answer, sources, metadata, state

    def _expire_if_too_slow(self, timeout):
        if self.state in ("pending", "running") and self.elapsed > timeout * 1000:
            self._finish(f"The server did not answer within {timeout} s", state="error")
        return self.state not in ("pending", "running")

    def _displayed_answer(self):
        return self.answer


class _Logs:
    def __init__(self, env):
        self.env, self.records, self.max_pending = env, {}, None

    def __bool__(self):
        return False

    def _queue_is_full(self, max_pending):
        self.max_pending = max_pending
        return sum(log.state in ("pending", "running") for log in self.records.values()) >= self.env.queue_size

    def _start(self, question, session_id, company_id, source_mode, language):
        log_id = len(self.records) + 1
        self.records[log_id] = _Log(self.env.uid, question, session_id, company_id, source_mode, language)
        return log_id

    def search(self, domain):
        log = self.records.get(domain[0][2])
        return log if log is not None and log.uid == self.env.uid else None


class _FakeEnv:
    def __init__(self):
        self.uid = 7
        self.context = {"lang": "fr_FR"}
        self.user = types.SimpleNamespace(lang="en_US", company_ids=types.SimpleNamespace(ids=[4, 2]))
        self.company = types.SimpleNamespace(id=4)
        self.logs = _Logs(self)
        self.attachments = MagicMock()
        self.timeout = 30
        self.queue_size = 20
        self.readable_models = {"res.partner"}

    def __contains__(self, model):
        return model in self.readable_models

    def __getitem__(self, model):
        if model == "miro.ai.log":
            return self.logs
        if model == "miro.ai.attachment":
            return self.attachments
        if model == "miro.ai.settings":
            settings = types.SimpleNamespace(request_timeout=self.timeout)
            return types.SimpleNamespace(sudo=lambda: types.SimpleNamespace(get_active_settings=lambda: settings))
        if model == "ir.model":
            return types.SimpleNamespace(_get=lambda name: types.SimpleNamespace(name="Contact"))
        return types.SimpleNamespace(check_access_rights=lambda mode, raise_exception: True)


@pytest.fixture(scope="module")
def main():
    """The controller module, imported under a stub package with a stub `odoo`."""
    with pytest.MonkeyPatch.context() as patch:
        odoo = types.ModuleType("odoo")
        odoo.__spec__ = importlib.machinery.ModuleSpec("odoo", None, origin="/stub/odoo/__init__.py")
        odoo._ = lambda message, **values: message % values if values else message
        odoo.http = types.ModuleType("odoo.http")
        odoo.http.Controller = object
        odoo.http.route = lambda *args, **kwargs: lambda function: function
        odoo.http.request = types.SimpleNamespace()
        odoo.tools = types.ModuleType("odoo.tools")
        odoo.tools.config = {"limit_time_real": 0, "limit_time_real_cron": -1}
        package = types.ModuleType("miro_ai")
        package.__path__ = [str(ADDON)]
        for name, module in {"odoo": odoo, "odoo.http": odoo.http, "odoo.tools": odoo.tools, "miro_ai": package}.items():
            patch.setitem(sys.modules, name, module)
        yield importlib.import_module("miro_ai.controllers.main")
        for name in [name for name in sys.modules if name.startswith("miro_ai.")]:
            del sys.modules[name]


@pytest.fixture
def env(main):
    main.request.env = _FakeEnv()
    return main.request.env


def _ask(main, **overrides):
    arguments = {"question": " how? ", "session_id": "s1", "source_mode": "system", **overrides}
    return main.MiroAiController().ask(**arguments)


@pytest.mark.parametrize("company_id, expected", [(2, 2), (3, 4), (None, 4), ("2", 4), ([2], 4)])
def test_the_company_is_the_one_active_in_the_web_client_when_it_is_the_users_own(main, env, company_id, expected):
    assert main.requester_company(env, company_id) == expected


@pytest.mark.parametrize("arguments", [{"question": "  "}, {"question": None}])
def test_an_empty_question_is_not_started(main, env, arguments):
    assert _ask(main, **arguments) == {"status": "error", "answer": "Please ask a question.", "sources": []}
    assert env.logs.records == {}


@pytest.mark.parametrize("source_mode", [None, "", "autre"])
def test_the_source_must_be_one_of_the_two_modes(main, env, source_mode):
    assert _ask(main, source_mode=source_mode) == {"status": "error", "answer": "Please choose a source.", "sources": []}


def test_the_question_is_recorded_with_its_requester_company_source_and_language(main, env):
    started = _ask(main, company_id=2)

    assert started == {"job_id": 1, "session_id": "s1"}
    log = env.logs.records[1]
    assert (log.uid, log.question, log.company_id, log.source_mode, log.language) == (7, "how?", 2, "system", "fr_FR")


def test_the_interface_language_falls_back_on_the_language_of_the_user(main, env):
    env.context = {}

    _ask(main)

    assert env.logs.records[1].language == "en_US"


def test_a_session_is_created_when_the_client_sends_none(main, env):
    assert _ask(main, session_id=None)["session_id"].startswith("odoo_session_7_")


def test_a_full_queue_refuses_the_question_without_recording_it(main, env):
    env.queue_size = 1
    _ask(main)

    refused = _ask(main)

    assert refused["answer"].startswith("The assistant is busy")
    assert list(env.logs.records) == [1]
    assert env.logs.max_pending == sys.modules["miro_ai.engine.config.settings"].ASK_JOB_MAX_PENDING


def test_a_request_is_pending_until_the_timeout_then_reported_as_too_slow(main, env):
    job_id = _ask(main)["job_id"]
    controller = main.MiroAiController()

    assert controller.ask_result(job_id=job_id) == {"status": "pending"}
    env.logs.records[job_id].state = "running"
    assert controller.ask_result(job_id=job_id) == {"status": "pending"}
    env.timeout = 0
    slow = controller.ask_result(job_id=job_id)

    assert slow["answer"].startswith("The server did not answer within 0 s")
    assert env.logs.records[job_id].state == "error"


def test_the_answer_of_a_finished_request_is_returned_with_its_checked_link(main, env):
    job_id = _ask(main)["job_id"]
    env.logs.records[job_id]._finish(
        "Il y a 4 partenaires.", sources=[{"source": "a.pdf"}],
        metadata={"route": "system", "confidence": 0.9, "verify_link": {"model": "res.partner", "domain": []}})

    payload = main.MiroAiController().ask_result(job_id=job_id)

    assert payload["answer"] == "Il y a 4 partenaires."
    assert payload["status"] == "success"
    assert payload["sources"] == [{"source": "a.pdf"}]
    assert (payload["route"], payload["confidence"], payload["session_id"]) == ("system", 0.9, "s1")
    assert payload["verify_link"] == {"model": "res.partner", "label": "Contact", "domain": []}


def test_the_link_is_dropped_when_the_user_may_not_read_the_model(main, env):
    env.readable_models = set()
    assert main._checked_verify_link({"model": "res.partner", "domain": []}) is None
    assert main._checked_verify_link(None) is None


def test_a_failed_answer_returns_its_message(main, env):
    job_id = _ask(main)["job_id"]
    env.logs.records[job_id]._finish("The assistant is temporarily unavailable.", state="error")

    result = main.MiroAiController().ask_result(job_id=job_id)

    assert result == {"status": "error", "answer": "The assistant is temporarily unavailable.", "sources": []}


@pytest.mark.parametrize("job_id", [None, "1", 99, ["list"]])
def test_an_unknown_request_is_no_longer_available(main, env, job_id):
    result = main.MiroAiController().ask_result(job_id=job_id)

    assert result["answer"].startswith("This answer is no longer available")


def test_the_request_of_another_user_looks_unknown(main, env):
    job_id = _ask(main)["job_id"]
    env.uid = 8

    assert main.MiroAiController().ask_result(job_id=job_id)["answer"].startswith("This answer")


def test_an_attached_file_is_read_then_kept_and_can_be_detached(main, env):
    controller = main.MiroAiController()

    attached = controller.attach(session_id="s1", filename="note.txt", content_base64="aGVsbG8=")

    assert attached == {"name": "note.txt", "characters": 5, "truncated": False}
    env.attachments._attach.assert_called_once_with("s1", "note.txt", "hello", "")
    assert controller.detach(session_id="s1", name="note.txt") == {}
    env.attachments._detach.assert_called_once_with("s1", "note.txt")


@pytest.mark.parametrize("filename, content, message", [
    ("a.txt", "%%%", "The file could not be read."),
    ("a.zip", "eA==", "This file type is not supported."),
    ("a.txt", "ICA=", "Nothing readable was found."),
])
def test_an_unusable_file_is_refused_with_a_message(main, env, filename, content, message):
    result = main.MiroAiController().attach(session_id="s1", filename=filename, content_base64=content)

    assert result["error"].startswith(message)


def test_an_attachment_error_without_a_message_falls_back_on_the_generic_one(main, env):
    assert main._attachment_error_message(ValueError()) == "The file could not be read."


def test_too_many_or_too_large_files_are_refused(main, env, monkeypatch):
    controller = main.MiroAiController()
    store = sys.modules["miro_ai.engine.document_rag.attachments.store"]
    env.attachments._attach.side_effect = store.AttachmentLimitReached("extra.txt")

    assert controller.attach(session_id="s1", filename="extra.txt", content_base64="aGVsbG8=") == {
        "error": "Too many files are attached to this conversation."}
    monkeypatch.setattr(sys.modules["miro_ai.engine.document_rag.attachments.attach"], "ATTACHMENT_MAX_BYTES", 3)
    assert controller.attach(session_id="s2", filename="a.txt", content_base64="x" * 100) == {
        "error": "This file is too large."}


def test_a_request_without_file_is_refused(main, env):
    controller = main.MiroAiController()

    assert controller.attach(session_id="s1", filename=None, content_base64="aGVsbG8=") == {"error": "No file received."}
    assert controller.detach(session_id="s1", name=None) == {"error": "No file received."}
