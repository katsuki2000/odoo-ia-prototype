"""The sources and the metadata of the history become JSON fields instead of JSON text.

Runs before the models are loaded. A value that is not valid JSON of the expected shape is dropped.
"""
import json


def _parse(text, expected_type):
    try:
        value = json.loads(text) if text else None
    except ValueError:
        return None
    return json.dumps(value) if isinstance(value, expected_type) else None


def migrate(cr, version):
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'miro_ai_log' AND column_name = 'sources_text'"
    )
    if not cr.fetchone():
        return
    cr.execute("ALTER TABLE miro_ai_log ADD COLUMN IF NOT EXISTS sources jsonb, ADD COLUMN IF NOT EXISTS metadata jsonb")
    cr.execute("SELECT id, sources_text, metadata_text FROM miro_ai_log")
    for log_id, sources, metadata in cr.fetchall():
        cr.execute(
            "UPDATE miro_ai_log SET sources = %s, metadata = %s WHERE id = %s",
            [_parse(sources, list), _parse(metadata, dict), log_id],
        )
    cr.execute("ALTER TABLE miro_ai_log DROP COLUMN sources_text, DROP COLUMN metadata_text")
