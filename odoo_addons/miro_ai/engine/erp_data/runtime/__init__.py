"""P9 runtime: execution sandbox, security boundary, schema discovery and types."""

from .discovery import is_undescribed, mark_described, require_described
from .errors import OrmRuntimeError, SchemaNotReadError
from .identity import require_execution_uid, resolve_company_scope
from .types import OrmObservation, OrmToolResult
from .validation import (
    DOMAIN_LEAF_OPS,
    DOMAIN_LOGICAL_OPS,
    assert_domain_within_companies,
    validate_domain,
    validate_field_list,
    validate_groupby,
    validate_model_name,
)

__all__ = [
    "DOMAIN_LEAF_OPS",
    "DOMAIN_LOGICAL_OPS",
    "OrmObservation",
    "OrmRuntimeError",
    "OrmToolResult",
    "SchemaNotReadError",
    "assert_domain_within_companies",
    "is_undescribed",
    "mark_described",
    "require_described",
    "require_execution_uid",
    "resolve_company_scope",
    "validate_domain",
    "validate_field_list",
    "validate_groupby",
    "validate_model_name",
]
