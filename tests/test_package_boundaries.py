"""Keep reusable packages independent of the listed collection/query commands."""

import ast
from importlib.util import resolve_name
from pathlib import Path


def test_reusable_packages_do_not_import_execution_commands() -> None:
    root = Path("src/dartness")
    commands = {
        "dartness.cash_report",
        "dartness.query_intake_cli",
        "dartness.cash_cell_handoff",
        "dartness.cash_bundle_runner",
        "dartness.universe_cash_runner",
        "dartness.dart_smoke",
        "dartness.dart_collect",
        "dartness.filing_tools",
        "dartness.small_cash_e2e",
        "dartness.listed_live_check",
        "dartness.profile_speed_probe",
    }
    for package in ("cash", "disclosures", "companies"):
        for source in (root / package).rglob("*.py"):
            for node in ast.walk(ast.parse(source.read_text())):
                if isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if node.level:
                        package_name = ".".join(source.parent.relative_to(root.parent).parts)
                        module = resolve_name("." * node.level + module, package_name)
                    imports = {module}
                    if module == "dartness":
                        imports.update(f"dartness.{alias.name}" for alias in node.names)
                elif isinstance(node, ast.Import):
                    imports = {alias.name for alias in node.names}
                else:
                    continue
                assert not imports & commands, f"{source}: reusable code imports a command"
