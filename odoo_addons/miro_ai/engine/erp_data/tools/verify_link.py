"""Build the "Check in Odoo" link of an ERP answer from the evidence dossier only.

The link is derived from what the agent actually read
(`scope.request` of the last row read, and of the earlier id reads of the same model), never from the text written by the LLM.
"""

from .read_tools import SCHEMA_METHODS

# Methods whose `scope.request` carries a domain, and `read`, which carries ids.
DOMAIN_METHODS = ('search', 'search_read', 'search_count', 'read_group')
IDS_METHOD = 'read'


def _clean_domain(domain):
    """Return the domain as a JSON-friendly list, or None when it is not a list."""
    if not isinstance(domain, (list, tuple)):
        return None
    return [list(item) if isinstance(item, tuple) else item for item in domain]


def _clean_ids(ids):
    if not isinstance(ids, (list, tuple)):
        return None
    cleaned = [value for value in ids if type(value) is int]
    if not cleaned or len(cleaned) != len(ids):
        return None
    return cleaned


def _data_reads(evidence_dossier):
    for item in evidence_dossier:
        if not isinstance(item, dict):
            continue
        scope = item.get('scope')
        if not isinstance(scope, dict) or scope.get('method') in SCHEMA_METHODS:
            continue
        if isinstance(scope.get('model'), str) and isinstance(scope.get('request'), dict):
            yield scope


def verify_link(evidence_dossier):
    """Return {'model': str, 'domain': list} for the last successful data read, or None.

    After an id read, the link holds every record the agent read by id on that model, not only the last call.
    """
    if not isinstance(evidence_dossier, (list, tuple)):
        return None
    scopes = list(_data_reads(evidence_dossier))
    if not scopes:
        return None
    scope = scopes[-1]
    method = scope.get('method')
    model = scope['model']
    request = scope['request']
    if method in DOMAIN_METHODS:
        domain = _clean_domain(request.get('domain'))
        if domain is None:
            return None
        return {'model': model, 'domain': domain}
    if method == IDS_METHOD:
        if _clean_ids(request.get('ids')) is None:
            return None
        ids = {}
        for item in scopes:
            if item['model'] == model and item.get('method') == IDS_METHOD:
                ids.update(dict.fromkeys(_clean_ids(item['request'].get('ids')) or []))
        return {'model': model, 'domain': [['id', 'in', list(ids)]]}
    return None


def stored_verify_link(value):
    """Return {'model': str, 'domain': list} from a link read back from the history, or None when malformed.

    The history is JSON written earlier: the shape is checked again before it is trusted, and the
    caller re-applies the access check and the label for the user who reopens the conversation.
    """
    if not isinstance(value, dict):
        return None
    model = value.get('model')
    domain = _clean_domain(value.get('domain'))
    if not isinstance(model, str) or not model or domain is None:
        return None
    return {'model': model, 'domain': domain}
