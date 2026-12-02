import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ADDON = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai"


@pytest.fixture
def settings_module(monkeypatch):
    odoo = types.ModuleType("odoo")
    odoo.models = types.SimpleNamespace(Model=object)
    odoo.fields = MagicMock()
    odoo.api = types.SimpleNamespace(model=lambda function: function, model_create_multi=lambda function: function)
    odoo._ = lambda message, *args: message
    exceptions = types.ModuleType("odoo.exceptions")
    exceptions.UserError = Exception
    odoo.exceptions = exceptions
    monkeypatch.setitem(sys.modules, "odoo", odoo)
    monkeypatch.setitem(sys.modules, "odoo.exceptions", exceptions)
    spec = importlib.util.spec_from_file_location("miro_ai_settings_under_test", ADDON / "models/miro_ai_settings.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_open_settings_action_targets_the_single_configuration(settings_module):
    record = types.SimpleNamespace(
        _name="miro.ai.settings",
        get_active_settings=lambda: types.SimpleNamespace(id=7),
    )
    action = settings_module.MiroAiSettings.action_open_settings(record)
    assert action["res_model"] == "miro.ai.settings"
    assert action["res_id"] == 7
    assert action["view_mode"] == "form"


def test_the_settings_hold_no_connection_to_a_backend(settings_module):
    source = (ADDON / "models/miro_ai_settings.py").read_text(encoding="utf-8")
    assert "api_url" not in source and "api_token" not in source
    assert "api_url" not in (ADDON / "views/miro_ai_settings_views.xml").read_text(encoding="utf-8")


def test_settings_model_is_not_readable_by_internal_users():
    lines = [
        line.strip()
        for line in (ADDON / "security/ir.model.access.csv").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("id,")
    ]
    for line in lines:
        parts = line.split(",")
        assert len(parts) >= 7, line
        if parts[2] == "model_miro_ai_settings":
            assert parts[3] != "base.group_user", line


def test_the_instance_configuration_is_edited_in_the_settings_form():
    form = (ADDON / "views/miro_ai_settings_views.xml").read_text(encoding="utf-8")
    for name in ("inference_host", "llm_base_url", "llm_model", "reasoning_trace_enabled", "drive_credentials_file"):
        assert f'<field name="{name}"' in form


def test_the_api_key_is_masked_in_the_settings_form():
    form = (ADDON / "views/miro_ai_settings_views.xml").read_text(encoding="utf-8")
    assert '<field name="llm_api_key" password="True"/>' in form
