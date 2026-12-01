"""Authentication of the Odoo account used by the evaluation scripts."""

import xmlrpc.client

from engine.config import settings
from evaluation.preflight import BackendUnavailable


def authenticate_odoo(login, password):
    common = xmlrpc.client.ServerProxy(f"{settings.ODOO_URL}/xmlrpc/2/common")
    uid = common.authenticate(settings.ODOO_DB, login, password, {})
    if not uid:
        raise BackendUnavailable(f"Odoo authentication failed for {login}.")
    return uid
