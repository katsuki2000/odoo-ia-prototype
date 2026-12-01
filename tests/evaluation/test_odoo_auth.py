import pytest

from evaluation import odoo_auth
from evaluation.preflight import BackendUnavailable


def _proxy(calls, uid):
    class Proxy:
        def __init__(self, url):
            calls.append(("proxy", url))

        def authenticate(self, db, login, password, context):
            calls.append((db, login, password, context))
            return uid

    return Proxy


def test_authentication_uses_the_explicit_benchmark_identity(monkeypatch):
    calls = []
    monkeypatch.setattr(odoo_auth.xmlrpc.client, "ServerProxy", _proxy(calls, 17))
    monkeypatch.setattr(odoo_auth.settings, "ODOO_DB", "odoo-test")
    monkeypatch.setattr(odoo_auth.settings, "ODOO_URL", "http://odoo.test")
    assert odoo_auth.authenticate_odoo("analyst@example.test", "secret") == 17
    assert calls == [
        ("proxy", "http://odoo.test/xmlrpc/2/common"),
        ("odoo-test", "analyst@example.test", "secret", {}),
    ]


def test_a_refused_login_is_reported_as_a_backend_error(monkeypatch):
    monkeypatch.setattr(odoo_auth.xmlrpc.client, "ServerProxy", _proxy([], False))
    with pytest.raises(BackendUnavailable, match="analyst@example.test"):
        odoo_auth.authenticate_odoo("analyst@example.test", "wrong")
