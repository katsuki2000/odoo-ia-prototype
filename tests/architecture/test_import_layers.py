"""Import direction between the shared kernel, the orchestration layer and the engines.

Engines (document_rag, erp_data) depend on the kernel only.
The kernel depends on neither the engines nor the orchestration layer.
KNOWN_VIOLATIONS lists the imports still to be removed; the test fails when a new
violation appears or when a listed one has been fixed, so the list only shrinks.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "odoo_addons" / "miro_ai"
ENGINE = ADDON / "engine"

ENGINES = ("engine.document_rag", "engine.erp_data")
KERNEL = ("engine.core.llm", "engine.core.session", "engine.core.schemas", "engine.core.evidence")
ORCHESTRATION = ("engine.core.graph", "engine.core.verification")

PRODUCTION = (ROOT / "api", ENGINE)
TOOLING = ("evaluation", "scripts", "tests")

KNOWN_VIOLATIONS = frozenset()


def _is_under(module, prefixes):
    return any(module == prefix or module.startswith(prefix + ".") for prefix in prefixes)


def _module_name(path):
    base = ADDON if ENGINE in path.parents else ROOT
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imported_modules(path):
    package = _module_name(path).split(".")
    if path.name != "__init__.py":
        package.pop()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - node.level + 1]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            yield module
            yield from (f"{module}.{alias.name}" for alias in node.names)


def _source_files():
    for package in ("core", "document_rag", "erp_data"):
        for path in sorted((ENGINE / package).rglob("*.py")):
            if "tests" not in path.parts and not path.name.startswith("test_"):
                yield path


def _forbidden_targets(source):
    if _is_under(source, ENGINES):
        return ORCHESTRATION
    if _is_under(source, KERNEL):
        return ENGINES + ORCHESTRATION
    return ()


def _current_violations():
    found = set()
    for path in _source_files():
        source = _module_name(path)
        forbidden = _forbidden_targets(source)
        for module in _imported_modules(path):
            if _is_under(module, forbidden):
                found.add((source, module))
    return found


def test_no_new_layer_violation():
    assert _current_violations() - KNOWN_VIOLATIONS == set()


def test_known_violations_are_still_present():
    assert KNOWN_VIOLATIONS - _current_violations() == set()


def test_production_never_imports_the_tooling():
    found = {
        (_module_name(path), module)
        for directory in PRODUCTION
        for path in sorted(directory.rglob("*.py"))
        for module in _imported_modules(path)
        if _is_under(module, TOOLING)
    }
    assert found == set()
