import importlib.util
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai/migrations/17.0.1.0.8/post-migration.py"


class _Cursor:
    def __init__(self, column=True, key="sk-test"):
        self.column, self.key, self.statements, self.last = column, key, [], ""

    def execute(self, statement, parameters=None):
        self.last = " ".join(statement.split())
        self.statements.append((self.last, parameters))

    def fetchone(self):
        if self.last.startswith("SELECT 1"):
            return (1,) if self.column else None
        return (self.key,) if self.key else None


def _migrate(cursor):
    spec = importlib.util.spec_from_file_location("miro_ai_post_migration_1_0_8", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.migrate(cursor, "17.0.1.0.7")
    return cursor.statements


def test_the_saved_key_moves_to_a_system_parameter_and_the_column_is_dropped():
    statements = _migrate(_Cursor())
    insert = next(parameters for statement, parameters in statements if statement.startswith("INSERT"))
    assert insert == ["miro_ai.llm_api_key", "sk-test"]
    assert statements[-1][0] == "ALTER TABLE miro_ai_settings DROP COLUMN llm_api_key"


def test_without_a_saved_key_only_the_column_is_dropped():
    statements = _migrate(_Cursor(key=None))
    assert not any(statement.startswith("INSERT") for statement, _ in statements)
    assert statements[-1][0] == "ALTER TABLE miro_ai_settings DROP COLUMN llm_api_key"


def test_a_database_already_migrated_is_left_alone():
    assert len(_migrate(_Cursor(column=False))) == 1
