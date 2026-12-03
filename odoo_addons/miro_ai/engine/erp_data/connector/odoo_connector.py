"""Read-only access to the Odoo ORM under the requester's identity, executed inside the Odoo process."""

import json
import logging
import re
import time
from datetime import date, datetime

from ...config import settings
from ...core.messages import user_language
from ...core.user_time import user_datetime, user_timezone
from .odoo_context import odoo_company_id_ctx, odoo_company_ids_ctx, odoo_db_ctx

logger = logging.getLogger(__name__)

MODEL_NAME_RE = re.compile(r"^[a-z][a-z0-9_.]*$")

_METHOD_FAILURE_PREFIX = {
    "search_read": "Failed to read from",
    "search": "Failed to search",
    "read": "Failed to read from",
    "search_count": "Failed to count",
    "name_search": "Failed to name_search",
    "read_group": "Failed to aggregate on",
    "fields_get": "Failed to fetch fields for",
}

FIELD_ATTRIBUTES = (
    "string", "type", "help", "relation", "selection", "required", "readonly", "store", "currency_field",
)
# `searchable` is requested for domain validation only, never shown to the model.
FIELDS_GET_REQUEST_ATTRIBUTES = FIELD_ATTRIBUTES + ("searchable",)


def model_allowed(model: str) -> bool:
    """The optional deployment allow-list, without the secret stores; Odoo applies the requester's rights after it."""
    allowed = settings.ODOO_ALLOWED_MODELS
    return (not allowed or model in allowed) and model not in settings.ODOO_DENIED_MODELS


class OdooConnectorError(Exception):
    """An ORM call was refused by the connector or failed in Odoo."""


def _execute(db: str, uid: int, model: str, method: str, args: list, kwargs: dict):
    """Run one call through Odoo's own RPC code path, without the network, and return it in its JSON wire form.

    Odoo is imported here so that this module stays importable outside an Odoo process.
    The superuser bypasses every access right: it is never a requester.
    """
    from odoo import SUPERUSER_ID
    from odoo.fields import Date, Datetime
    from odoo.service.model import execute_kw

    if uid == SUPERUSER_ID:
        raise OdooConnectorError("The Odoo superuser cannot be used as a requester.")

    def encode(value):
        if isinstance(value, datetime):
            return user_datetime(value) if user_timezone() else Datetime.to_string(value)
        if isinstance(value, date):
            return Date.to_string(value)
        if isinstance(value, bytes):
            return value.decode()
        raise TypeError(f"{type(value).__name__} is not JSON serializable")

    return json.loads(json.dumps(execute_kw(db, uid, model, method, args, kwargs), default=encode))


class OdooConnector:
    """Read-only ORM calls. Each call opens its own cursor, and Odoo applies the access rights of `uid`."""

    _ALLOWED_METHODS = frozenset({
        "search_read", "search", "read", "search_count",
        "name_search", "read_group", "fields_get", "get_available_models", "miro_ai_search_fields",
    })

    def __init__(self, db: str | None = None):
        self._db = db

    @property
    def db(self) -> str:
        """Explicit database, else the one signed into the request identity; never a configured fallback."""
        db = self._db or odoo_db_ctx.get()
        if not db:
            raise OdooConnectorError("No Odoo database: the request identity carries none and none was given to the connector.")
        return db

    def _check_whitelist(self, model: str):
        """Apply optional deployment restrictions before Odoo's own access checks."""
        if not MODEL_NAME_RE.fullmatch(model):
            raise OdooConnectorError(f"Model {model} is not a valid Odoo model name.")
        if not model_allowed(model):
            raise OdooConnectorError(f"Model {model} is not readable by the assistant.")

    def _session_orm_context(self) -> dict:
        """Companies of the requester (Odoo 17 takes the first allowed one as active), their language and time zone,
        so that names, labels, selection values and date groupings are read as the requester sees them."""
        company_id = odoo_company_id_ctx.get()
        ids = [int(x) for x in odoo_company_ids_ctx.get() or []]
        if company_id is not None:
            ids = [int(company_id)] + [x for x in ids if x != int(company_id)]
        context = {"allowed_company_ids": ids} if ids else {}
        if language := user_language():
            context["lang"] = language
        if time_zone := user_timezone():
            context["tz"] = time_zone
        return context

    def _execute_kw(
        self, uid: int, model: str, method: str, args: list, kwargs: dict | None = None, check_model: bool = True,
    ):
        if method not in self._ALLOWED_METHODS:
            raise OdooConnectorError(f"Method {method!r} is not allowed: only read-only ORM methods are permitted.")
        if check_model:
            self._check_whitelist(model)
        kwargs = dict(kwargs or {})
        session_ctx = self._session_orm_context()
        if session_ctx:
            kwargs["context"] = {**(kwargs.get("context") or {}), **session_ctx}
        try:
            t0 = time.perf_counter()
            result = _execute(self.db, uid, model, method, args, kwargs)
            logger.info("ORM %.1fms: %s.%s", (time.perf_counter() - t0) * 1000, model, method)
            return result
        except OdooConnectorError:
            raise
        except Exception as e:
            logger.error("ORM %s error on %s: %s", method, model, e)
            prefix = _METHOD_FAILURE_PREFIX.get(method, f"Failed {method} on")
            raise OdooConnectorError(f"{prefix} {model}: {e}")

    def search_read(self, uid: int, model: str, domain: list = None, fields: list = None, limit: int = 0, order: str = None, **extra_kwargs) -> list[dict]:
        kwargs = {"fields": fields if fields is not None else []}
        if limit > 0:
            kwargs["limit"] = limit
        if order:
            kwargs["order"] = order
        kwargs.update(extra_kwargs)
        return self._execute_kw(uid, model, "search_read", [domain if domain is not None else []], kwargs)

    def search(
        self,
        uid: int,
        model: str,
        domain: list | None = None,
        limit: int = 0,
        order: str | None = None,
        offset: int = 0,
    ) -> list[int]:
        kwargs: dict = {}
        if limit > 0:
            kwargs["limit"] = limit
        if order:
            kwargs["order"] = order
        if offset > 0:
            kwargs["offset"] = offset
        return self._execute_kw(uid, model, "search", [domain if domain is not None else []], kwargs)

    def read(self, uid: int, model: str, ids: list[int], fields: list | None = None) -> list[dict]:
        return self._execute_kw(uid, model, "read", [ids], {"fields": fields if fields is not None else []})

    def search_count(self, uid: int, model: str, domain: list | None = None) -> int:
        return int(self._execute_kw(uid, model, "search_count", [domain if domain is not None else []], {}))

    def name_search(
        self,
        uid: int,
        model: str,
        name: str = "",
        domain: list | None = None,
        operator: str = "ilike",
        limit: int = 0,
    ) -> list:
        kwargs: dict = {"args": domain if domain is not None else [], "operator": operator}
        if limit > 0:
            kwargs["limit"] = limit
        return self._execute_kw(uid, model, "name_search", [name or ""], kwargs)

    def read_group(self, uid: int, model: str, domain: list, fields: list, groupby: list, **extra_kwargs) -> list[dict]:
        """Pass lazy=False to group by every field of `groupby` at once instead of the first one only."""
        return self._execute_kw(uid, model, "read_group", [domain, fields, groupby], extra_kwargs)

    def available_models(self, uid: int) -> list[dict]:
        """Models the requester may read, with their labels (standard `ir.model.get_available_models`).

        The method is public to every internal user and applies their read rights; the deployment
        restrictions are applied to its rows, not to `ir.model` itself."""
        rows = self._execute_kw(uid, "ir.model", "get_available_models", [], check_model=False)
        return [row for row in rows if model_allowed(row["model"])]

    def matching_fields(self, uid: int, query: str) -> list[dict]:
        """Fields whose label or name holds every word of the query, on the models the requester may read."""
        rows = self._execute_kw(uid, "ir.model", "miro_ai_search_fields", [query], check_model=False)
        return [row for row in rows if model_allowed(row["model"])]

    def fields_get(self, uid: int, model: str, field_names: list | None = None) -> dict:
        """Schema of a model, or only of the given fields."""
        return self._execute_kw(
            uid,
            model,
            "fields_get",
            [field_names] if field_names else [],
            {"attributes": list(FIELDS_GET_REQUEST_ATTRIBUTES)},
        )
