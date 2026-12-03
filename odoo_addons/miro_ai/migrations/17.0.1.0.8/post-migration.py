"""The API key becomes write-only: its stored value moves to a system parameter, out of the readable settings."""

LLM_API_KEY_PARAMETER = 'miro_ai.llm_api_key'


def migrate(cr, version):
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'miro_ai_settings' AND column_name = 'llm_api_key'"
    )
    if not cr.fetchone():
        return
    cr.execute("SELECT llm_api_key FROM miro_ai_settings WHERE llm_api_key IS NOT NULL AND llm_api_key != '' LIMIT 1")
    row = cr.fetchone()
    if row:
        cr.execute("""
            INSERT INTO ir_config_parameter (key, value, create_date, write_date)
            VALUES (%s, %s, now() at time zone 'UTC', now() at time zone 'UTC')
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
        """, [LLM_API_KEY_PARAMETER, row[0]])
    cr.execute("ALTER TABLE miro_ai_settings DROP COLUMN llm_api_key")
