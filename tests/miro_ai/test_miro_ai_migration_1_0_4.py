import importlib.util
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai/migrations/17.0.1.0.4/pre-migration.py"


class _Cursor:
    def __init__(self):
        self.statements = []

    def execute(self, statement):
        self.statements.append(" ".join(statement.split()))


def test_the_backend_address_and_the_shared_secret_are_dropped():
    spec = importlib.util.spec_from_file_location("miro_ai_pre_migration_1_0_4", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cursor = _Cursor()

    module.migrate(cursor, "17.0.1.0.3")

    assert cursor.statements == [
        "ALTER TABLE miro_ai_settings DROP COLUMN IF EXISTS api_url, DROP COLUMN IF EXISTS api_token"]
