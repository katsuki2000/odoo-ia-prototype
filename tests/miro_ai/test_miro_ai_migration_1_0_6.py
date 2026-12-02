import importlib.util
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai/migrations/17.0.1.0.6/pre-migration.py"


class _Cursor:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=None):
        self.statements.append(" ".join(statement.split()))


def test_the_reasoning_trace_is_turned_off_on_upgrade():
    spec = importlib.util.spec_from_file_location("miro_ai_pre_migration_1_0_6", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cursor = _Cursor()

    module.migrate(cursor, "17.0.1.0.5")

    assert cursor.statements == ["UPDATE miro_ai_settings SET reasoning_trace_enabled = false"]
