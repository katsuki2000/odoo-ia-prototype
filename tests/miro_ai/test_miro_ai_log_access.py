"""The access rules of the history follow module updates; their effect is tested in Odoo (miro_ai/tests/test_access.py)."""

from pathlib import Path
from xml.etree import ElementTree

SECURITY = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai/security"
LOG_RULES = {"rule_miro_ai_log_user"}


def test_log_rules_are_updated_with_the_module():
    root = ElementTree.parse(SECURITY / "miro_ai_security.xml").getroot()
    for data in root.findall("data"):
        ids = {record.get("id") for record in data.findall("record")}
        if ids & LOG_RULES:
            assert data.get("noupdate") != "1"
