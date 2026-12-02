import importlib.util
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai/migrations/17.0.1.0.5/pre-migration.py"


class _Cursor:
    def __init__(self, rows, legacy=True):
        self.rows, self.legacy, self.statements = rows, legacy, []

    def execute(self, statement, parameters=None):
        self.statements.append((" ".join(statement.split()), parameters))

    def fetchone(self):
        return (1,) if self.legacy else None

    def fetchall(self):
        return self.rows


def _migrate(cursor):
    spec = importlib.util.spec_from_file_location("miro_ai_pre_migration_1_0_5", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.migrate(cursor, "17.0.1.0.4")
    return cursor.statements


def test_the_json_texts_are_copied_into_the_json_columns_and_the_invalid_ones_dropped():
    statements = _migrate(_Cursor([(1, "[1]", '{"route": "system"}'), (2, "not json", '["list"]'), (3, None, "")]))

    updates = [parameters for statement, parameters in statements if statement.startswith("UPDATE")]
    assert updates == [["[1]", '{"route": "system"}', 1], [None, None, 2], [None, None, 3]]
    assert statements[-1][0] == "ALTER TABLE miro_ai_log DROP COLUMN sources_text, DROP COLUMN metadata_text"


def test_a_database_without_the_old_columns_is_left_alone():
    assert len(_migrate(_Cursor([], legacy=False))) == 1
