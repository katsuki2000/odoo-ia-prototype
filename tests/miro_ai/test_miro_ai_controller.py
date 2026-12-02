import importlib
import importlib.machinery
import sys
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ADDON = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai"


class _FakeEnv:
    def __init__(self):
        self.uid = 7
        self.cr = types.SimpleNamespace(dbname="prod_db")
        self.context = {"lang": "fr_FR"}
        self.user = types.SimpleNamespace(lang="en_US", company_ids=types.SimpleNamespace(ids=[4, 2]))
        self.company = types.SimpleNamespace(id=4)
        self.log = MagicMock()
        self.timeout = 30
        self.readable_models = {"res.partner"}

    def __contains__(self, model):
        return model in self.readable_models

    def __getitem__(self, model):
        if model == "miro.ai.log":
            return self.log
        if model == "miro.ai.settings":
            settings = types.SimpleNamespace(
                request_timeout=self.timeout, inference_host="http://llm:11434", llm_base_url="https://api.example.com/v1",
                llm_model="other-model", llm_api_key="secret", reasoning_trace_enabled=False)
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
        package = types.ModuleType("miro_ai")
        package.__path__ = [str(ADDON)]
        patch.setitem(sys.modules, "odoo", odoo)
        patch.setitem(sys.modules, "odoo.http", odoo.http)
        patch.setitem(sys.modules, "miro_ai", package)
        yield importlib.import_module("miro_ai.controllers.main")
        for name in [name for name in sys.modules if name.startswith("miro_ai.")]:
            del sys.modules[name]


@pytest.fixture
def env(main):
    main.request.env = _FakeEnv()
    main.ask_jobs = type(main.ask_jobs)(workers=2, max_pending=1, ttl_seconds=60)
    return main.request.env


def _response(main, **fields):
    schemas = sys.modules["miro_ai.engine.core.schemas"]
    return schemas.AssistantResponse(**{"answer": "Il y a 4 partenaires.", "confidence": 0.9, **fields})


def _wait_until_finished(main, job_id, uid=7):
    deadline = time.monotonic() + 5
    while main.ask_jobs.get(job_id, uid).status == "pending":
        assert time.monotonic() < deadline
        time.sleep(0.01)


def _ask(main, **overrides):
    arguments = {"question": " how? ", "session_id": "s1", "source_mode": "system", **overrides}
    return main.MiroAiController().ask(**arguments)


@pytest.mark.parametrize("company_id, expected", [(2, 2), (3, 4), (None, 4), ("2", 4), ([2], 4)])
def test_the_company_is_the_one_active_in_the_web_client_when_it_is_the_users_own(main, env, company_id, expected):
    assert main.requester_company(env, company_id) == expected


@pytest.mark.parametrize("arguments", [{"question": "  "}, {"question": None}])
def test_an_empty_question_is_not_started(main, env, arguments):
    assert _ask(main, **arguments) == {"answer": "Please ask a question.", "sources": []}


@pytest.mark.parametrize("source_mode", [None, "", "autre"])
def test_the_source_must_be_one_of_the_two_modes(main, env, source_mode):
    assert _ask(main, source_mode=source_mode) == {"answer": "Please choose a source.", "sources": []}


def test_the_question_runs_under_the_identity_of_the_requester(main, env, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "answer_question", lambda *args: calls.append(args) or _response(main))

    started = _ask(main, company_id=2)

    assert started["session_id"] == "s1"
    _wait_until_finished(main, started["job_id"])
    assert [call[:7] for call in calls] == [("how?", "s1", "system", 7, 2, "fr_FR", "prod_db")]


def test_the_question_carries_the_configuration_entered_by_the_administrator(main, env, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "answer_question", lambda *args: calls.append(args) or _response(main))

    _wait_until_finished(main, _ask(main)["job_id"])

    config = calls[0][7]
    assert (config.inference_host, config.llm_base_url, config.llm_model, config.llm_api_key, config.trace_enabled) == (
        "http://llm:11434", "https://api.example.com/v1", "other-model", "secret", False)


def test_the_interface_language_falls_back_on_the_language_of_the_user(main, env, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "answer_question", lambda *args: calls.append(args) or _response(main))
    env.context = {}

    _wait_until_finished(main, _ask(main)["job_id"])

    assert calls[0][5] == "en_US"


def test_a_session_is_created_when_the_client_sends_none(main, env, monkeypatch):
    monkeypatch.setattr(main, "answer_question", lambda *args: _response(main))

    assert _ask(main, session_id=None)["session_id"].startswith("odoo_session_7_")


def test_a_busy_assistant_says_so_and_the_refusal_is_logged(main, env, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(main, "answer_question", lambda *args: release.wait(5) and _response(main))
    _ask(main)

    refused = _ask(main)
    release.set()

    assert refused["answer"].startswith("The assistant is busy")
    assert env.log.log_query.call_args.kwargs["state"] == "error"


def test_the_answer_of_a_finished_job_is_returned_and_logged(main, env, monkeypatch):
    schemas = sys.modules["miro_ai.engine.core.schemas"]
    evidence = sys.modules["miro_ai.engine.core.evidence"]
    read = evidence.make_evidence(
        evidence.EvidenceSourceType.ORM, "4 partners", "orm_runtime.search_count",
        scope={"method": "search_count", "model": "res.partner", "request": {"model": "res.partner", "domain": []}})
    answer = _response(
        main, route="system", ocr_warning=True, evidence_dossier=[read],
        sources=[schemas.SourceReference(source="a.pdf", doc_type="pdf", title="a", snippet="s")])
    monkeypatch.setattr(main, "answer_question", lambda *args: answer)
    job_id = _ask(main)["job_id"]
    _wait_until_finished(main, job_id)

    payload = main.MiroAiController().ask_result(job_id=job_id, session_id="s1")

    assert payload["answer"].startswith("Il y a 4 partenaires.\n\nWarning: this information comes from a scanned")
    assert payload["sources"][0]["source"] == "a.pdf"
    assert (payload["route"], payload["confidence"], payload["session_id"]) == ("system", 0.9, "s1")
    assert payload["verify_link"] == {"model": "res.partner", "label": "Contact", "domain": []}
    logged = env.log.log_query.call_args.kwargs
    assert (logged["question"], logged["state"], logged["session_id"]) == ("how?", "success", "s1")
    assert logged["metadata"]["route"] == "system"


def test_the_link_is_dropped_when_the_user_may_not_read_the_model(main, env):
    env.readable_models = set()
    assert main._checked_verify_link({"model": "res.partner", "domain": []}) is None
    assert main._checked_verify_link(None) is None


def test_a_job_is_pending_until_the_timeout_then_reported_as_too_slow(main, env, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(main, "answer_question", lambda *args: release.wait(5) and _response(main))
    job_id = _ask(main)["job_id"]
    controller = main.MiroAiController()

    assert controller.ask_result(job_id=job_id, session_id="s1") == {"status": "pending"}
    env.timeout = 0
    time.sleep(0.01)
    slow = controller.ask_result(job_id=job_id, session_id="s1")
    release.set()

    assert slow["answer"].startswith("The server did not answer within 0 s")
    assert env.log.log_query.call_args.kwargs["state"] == "error"


def test_a_failed_job_is_reported_as_unavailable_and_logged(main, env, monkeypatch):
    def failing(*args):
        raise ConnectionError("inference server down")

    monkeypatch.setattr(main, "answer_question", failing)
    job_id = _ask(main)["job_id"]
    _wait_until_finished(main, job_id)

    result = main.MiroAiController().ask_result(job_id=job_id, session_id="s1")

    assert result["answer"].startswith("The assistant is temporarily unavailable")
    assert env.log.log_query.call_args.kwargs["state"] == "error"


@pytest.mark.parametrize("job_id", [None, "unknown", ["list"]])
def test_an_unknown_job_is_no_longer_available(main, env, job_id):
    result = main.MiroAiController().ask_result(job_id=job_id, session_id="s1")

    assert result["answer"].startswith("This answer is no longer available")


def test_the_job_of_another_user_looks_unknown(main, env, monkeypatch):
    monkeypatch.setattr(main, "answer_question", lambda *args: _response(main))
    job_id = _ask(main)["job_id"]
    env.uid = 8

    assert main.MiroAiController().ask_result(job_id=job_id, session_id="s1")["answer"].startswith("This answer")


def test_an_attached_file_is_kept_for_its_owner_and_can_be_detached(main, env):
    store = sys.modules["miro_ai.engine.document_rag.attachments.store"]
    controller = main.MiroAiController()

    attached = controller.attach(session_id="s1", filename="note.txt", content_base64="aGVsbG8=")

    assert attached == {"name": "note.txt", "characters": 5, "truncated": False}
    assert store.attachment_chunks("s1", owner_uid=7)[0]["document"] == "hello"
    assert controller.detach(session_id="s1", name="note.txt") == {}
    assert store.attachment_chunks("s1", owner_uid=7) == []


@pytest.mark.parametrize("filename, content, message", [
    ("a.txt", "%%%", "The file could not be read."),
    ("a.zip", "eA==", "This file type is not supported."),
    ("a.txt", "ICA=", "Nothing readable was found."),
])
def test_an_unusable_file_is_refused_with_a_message(main, env, filename, content, message):
    result = main.MiroAiController().attach(session_id="s1", filename=filename, content_base64=content)

    assert result["error"].startswith(message)


def test_too_many_or_too_large_files_are_refused(main, env, monkeypatch):
    controller = main.MiroAiController()
    settings = sys.modules["miro_ai.engine.config.settings"]
    for index in range(settings.ATTACHMENT_MAX_PER_SESSION):
        controller.attach(session_id="s1", filename=f"{index}.txt", content_base64="aGVsbG8=")

    assert controller.attach(session_id="s1", filename="extra.txt", content_base64="aGVsbG8=") == {
        "error": "Too many files are attached to this conversation."}
    monkeypatch.setattr(sys.modules["miro_ai.engine.document_rag.attachments.attach"], "ATTACHMENT_MAX_BYTES", 3)
    assert controller.attach(session_id="s2", filename="a.txt", content_base64="x" * 100) == {
        "error": "This file is too large."}


def test_a_request_without_file_is_refused(main, env):
    controller = main.MiroAiController()

    assert controller.attach(session_id="s1", filename=None, content_base64="aGVsbG8=") == {"error": "No file received."}
    assert controller.detach(session_id="s1", name=None) == {"error": "No file received."}
