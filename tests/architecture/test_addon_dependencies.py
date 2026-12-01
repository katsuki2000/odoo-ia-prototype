"""The addon declares what the engine needs: manifest, requirements.txt and imports must agree."""

import ast
import sys
from importlib.metadata import packages_distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "odoo_addons" / "miro_ai"
OPTIONAL_IMPORTS = {"faster_whisper"}
PROVIDED_BY_ODOO = {"odoo"}


def _manifest():
    return ast.literal_eval((ADDON / "__manifest__.py").read_text(encoding="utf-8"))


def _requirement_lines(path):
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")}


def _distribution_name(requirement):
    name = requirement
    for separator in "=<>~! ;[":
        name = name.split(separator)[0]
    return name.lower().replace("_", "-")


def _third_party_imports():
    found = set()
    for path in (ADDON / "engine").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                found.add(node.module.split(".")[0])
    return found - set(sys.stdlib_module_names) - PROVIDED_BY_ODOO - OPTIONAL_IMPORTS


def _declared_modules():
    return {module.split(".")[0] for module in _manifest()["external_dependencies"]["python"]}


def test_every_import_of_the_engine_is_declared_in_the_manifest():
    assert _third_party_imports() - _declared_modules() == set()


def test_every_declared_module_is_still_imported_by_the_engine():
    assert _declared_modules() - _third_party_imports() == set()


def test_every_declared_module_comes_from_a_listed_requirement():
    requirements = {_distribution_name(line) for line in _requirement_lines(ADDON / "requirements.txt")}
    distributions = packages_distributions()
    missing = {
        module for module in _declared_modules()
        if not {name.lower().replace("_", "-") for name in distributions.get(module, [])} & requirements
    }
    assert missing == set()


def test_requirements_match_the_pinned_project_requirements():
    assert _requirement_lines(ADDON / "requirements.txt") - _requirement_lines(ROOT / "requirements.txt") == set()
