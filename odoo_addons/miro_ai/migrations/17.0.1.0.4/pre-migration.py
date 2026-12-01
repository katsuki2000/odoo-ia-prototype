"""The assistant runs inside Odoo: the backend address and the secret shared with it are dropped."""


def migrate(cr, version):
    cr.execute("ALTER TABLE miro_ai_settings DROP COLUMN IF EXISTS api_url, DROP COLUMN IF EXISTS api_token")
