"""Unit tests of the OdooConnector: read-only enforcement, model allow-list, database resolution, wire format."""

import sys
import types
from datetime import date, datetime
from unittest.mock import MagicMock

import pytest

from engine.config import settings
from engine.erp_data.connector import odoo_connector
from engine.erp_data.connector.odoo_connector import OdooConnector, OdooConnectorError
from engine.erp_data.connector.odoo_context import odoo_db_ctx


@pytest.fixture
def execute(monkeypatch):
    mock = MagicMock(return_value=[])
    monkeypatch.setattr(odoo_connector, "_execute", mock)
    return mock


def test_optional_model_allowlist_enforcement(monkeypatch, execute):
    monkeypatch.setattr(settings, "ODOO_ALLOWED_MODELS", frozenset({"res.partner"}))
    with pytest.raises(OdooConnectorError, match="not readable by the assistant"):
        OdooConnector(db="test").search_read(7, "x_custom.record", domain=[], fields=["name"])
    execute.assert_not_called()


def test_custom_models_are_allowed_by_default(execute):
    execute.return_value = [1]
    assert OdooConnector(db="test").search(7, "x_custom.record", domain=[], limit=1) == [1]
    assert execute.call_args[0][2] == "x_custom.record"


def test_available_models_applies_the_allow_list_to_the_rows_not_to_ir_model(monkeypatch, execute):
    rows = [
        {"model": "res.partner", "display_name": "Contact"},
        {"model": "sale.order", "display_name": "Sales Order"},
    ]
    execute.return_value = rows
    monkeypatch.setattr(settings, "ODOO_ALLOWED_MODELS", frozenset({"res.partner"}))
    assert OdooConnector(db="test").available_models(7) == rows[:1]
    assert execute.call_args[0][2:4] == ("ir.model", "get_available_models")


def test_matching_fields_asks_odoo_under_the_requester_and_applies_the_allow_list(monkeypatch, execute):
    execute.return_value = [{"model": "miro.ai.settings", "model_label": "Settings", "field": "drive_folder_ids",
                             "field_label": "Google Drive folder IDs"},
                            {"model": "res.partner", "model_label": "Contact", "field": "x_drive",
                             "field_label": "Drive"}]
    monkeypatch.setattr(settings, "ODOO_ALLOWED_MODELS", frozenset({"miro.ai.settings"}))

    rows = OdooConnector(db="test").matching_fields(7, "Drive")

    assert [row["field"] for row in rows] == ["drive_folder_ids"]
    assert execute.call_args[0][1:5] == (7, "ir.model", "miro_ai_search_fields", ["Drive"])


@pytest.mark.parametrize("model", ["Res.Partner", "res partner", "res.partner; drop", ""])
def test_invalid_model_names_are_refused(execute, model):
    with pytest.raises(OdooConnectorError, match="not a valid Odoo model name"):
        OdooConnector(db="test").search(7, model)
    execute.assert_not_called()


@pytest.mark.parametrize("method", ["write", "create", "unlink", "action_confirm"])
def test_only_read_only_methods_are_allowed(execute, method):
    with pytest.raises(OdooConnectorError, match="read-only"):
        OdooConnector(db="test")._execute_kw(7, "res.partner", method, [[1]], {})
    execute.assert_not_called()


@pytest.mark.parametrize(
    ("method", "args", "expected_message"),
    [
        ("search_read", (7, "res.partner", [], ["name"]), "Failed to read"),
        ("read_group", (7, "sale.order", [], ["amount_total:sum"], ["state"]), "Failed to aggregate"),
        ("fields_get", (7, "res.partner"), "Failed to fetch fields"),
    ],
)
def test_an_odoo_refusal_is_reported_once_under_the_request_identity(execute, method, args, expected_message):
    execute.side_effect = Exception("Access Denied")
    with pytest.raises(OdooConnectorError, match=f"{expected_message}.*Access Denied"):
        getattr(OdooConnector(db="test"), method)(*args)
    assert execute.call_count == 1
    assert execute.call_args[0][1] == 7


def test_request_database_is_used_for_the_call(execute):
    token = odoo_db_ctx.set("from_request")
    try:
        OdooConnector().search(7, "res.partner")
    finally:
        odoo_db_ctx.reset(token)
    assert execute.call_args[0][0] == "from_request"


def test_explicit_database_wins_over_the_request_database(execute):
    token = odoo_db_ctx.set("from_request")
    try:
        OdooConnector(db="explicit").search(7, "res.partner")
    finally:
        odoo_db_ctx.reset(token)
    assert execute.call_args[0][0] == "explicit"


def test_call_without_any_database_is_refused(monkeypatch, execute):
    monkeypatch.setenv("ODOO_DB", "configured")
    with pytest.raises(OdooConnectorError, match="No Odoo database"):
        OdooConnector().search(7, "res.partner")
    execute.assert_not_called()


def test_search_read_count_name_search_dispatch(execute):
    connector = OdooConnector(db="test")
    execute.return_value = [(10, "Acme")]
    assert connector.name_search(3, "res.partner", name="Ac", limit=5) == [(10, "Acme")]
    assert execute.call_args[0][3:] == ("name_search", ["Ac"], {"args": [], "operator": "ilike", "limit": 5})
    execute.return_value = 4
    assert connector.search_count(3, "res.partner", [("is_company", "=", True)]) == 4
    execute.return_value = [{"id": 10, "name": "Acme"}]
    assert connector.read(3, "res.partner", [10], fields=["name"]) == [{"id": 10, "name": "Acme"}]


@pytest.fixture
def fake_odoo(monkeypatch):
    """Stand-in for the Odoo modules imported by `_execute`, so the wire format is tested outside Odoo."""
    execute_kw = MagicMock()
    root = types.ModuleType("odoo")
    root.SUPERUSER_ID = 1
    fields = types.ModuleType("odoo.fields")
    fields.Date = types.SimpleNamespace(to_string=lambda value: value.strftime("%Y-%m-%d"))
    fields.Datetime = types.SimpleNamespace(to_string=lambda value: value.strftime("%Y-%m-%d %H:%M:%S"))
    model = types.ModuleType("odoo.service.model")
    model.execute_kw = execute_kw
    for name, module in {
        "odoo": root,
        "odoo.fields": fields,
        "odoo.service": types.ModuleType("odoo.service"),
        "odoo.service.model": model,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return execute_kw


def test_results_keep_the_json_form_the_xml_rpc_layer_returned(fake_odoo):
    fake_odoo.return_value = [{
        "id": 1,
        "partner_id": (5, "Acme"),
        "date": date(2026, 12, 1),
        "write_date": datetime(2026, 12, 1, 8, 30, 15, 123),
        "parent_id": False,
        "note": b"abc",
    }]
    assert odoo_connector._execute("db", 7, "res.partner", "read", [[1]], {}) == [{
        "id": 1,
        "partner_id": [5, "Acme"],
        "date": "2026-12-01",
        "write_date": "2026-12-01 08:30:15",
        "parent_id": False,
        "note": "abc",
    }]
    fake_odoo.assert_called_once_with("db", 7, "res.partner", "read", [[1]], {})


def test_a_value_without_json_form_is_reported_not_returned(fake_odoo):
    fake_odoo.return_value = [{"value": object()}]
    with pytest.raises(TypeError, match="not JSON serializable"):
        odoo_connector._execute("db", 7, "res.partner", "read", [[1]], {})


def test_the_superuser_is_never_a_requester(fake_odoo):
    with pytest.raises(OdooConnectorError, match="superuser"):
        OdooConnector(db="test").search(1, "res.partner")
    fake_odoo.assert_not_called()


def test_odoo_reads_names_and_labels_in_the_language_of_the_requester(execute):
    from engine.core.messages import bound_language

    with bound_language("fr_FR"):
        OdooConnector(db="test").search_read(7, "res.partner", domain=[], fields=["name"])
    OdooConnector(db="test").search_read(7, "res.partner", domain=[], fields=["name"])

    with_language, without_language = (call.args[5].get("context", {}) for call in execute.call_args_list)
    assert with_language["lang"] == "fr_FR"
    assert "lang" not in without_language


def test_datetimes_are_given_in_the_time_zone_of_the_requester_and_dates_unchanged(fake_odoo):
    from engine.core.user_time import bound_timezone

    fake_odoo.return_value = [{"write_date": datetime(2026, 12, 1, 8, 30, 15), "date": date(2026, 12, 1)}]
    with bound_timezone("Indian/Antananarivo"):
        rows = odoo_connector._execute("db", 7, "res.partner", "read", [[1]], {})

    assert rows == [{"write_date": "2026-12-01 11:30:15+03:00", "date": "2026-12-01"}]


def test_odoo_groups_dates_in_the_time_zone_of_the_requester(execute):
    from engine.core.user_time import bound_timezone

    with bound_timezone("Europe/Paris"):
        OdooConnector(db="test").read_group(7, "sale.order", [], ["amount_total:sum"], ["date_order:day"])

    assert execute.call_args.args[5]["context"]["tz"] == "Europe/Paris"


def test_the_secret_store_of_odoo_is_never_read_nor_listed(execute):
    with pytest.raises(OdooConnectorError, match="not readable by the assistant"):
        OdooConnector(db="test").search_read(2, "ir.config_parameter", domain=[], fields=["value"])
    execute.assert_not_called()
    execute.return_value = [{"model": "ir.config_parameter", "display_name": "System Parameter"},
                            {"model": "res.partner", "display_name": "Contact"}]
    assert [row["model"] for row in OdooConnector(db="test").available_models(2)] == ["res.partner"]
