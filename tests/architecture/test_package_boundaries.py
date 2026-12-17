"""Keep features independent of each other and of commands that orchestrate them."""

import ast
from collections.abc import Mapping
from pathlib import Path

import pytest

from tests.architecture.import_graph import (
    FEATURES,
    SHARED,
    assert_boundary,
    imports,
    matches,
    repository_graph,
)

# subagent_handoff supplies the recorded data type used by cash workflows.
# Its own dependency limits are tested in test_interpretation_architecture.py.
COMMANDS = {
    "dartness.cash_report",
    "dartness.query_intake_cli",
    "dartness.review.cash_cell_handoff",
    "dartness.cash_bundle_runner",
    "dartness.universe_cash_runner",
    "dartness.dart_smoke",
    "dartness.dart_collect",
    "dartness.filing_tools",
    "dartness.small_cash_e2e",
    "dartness.listed_live_check",
    "dartness.profile_speed_probe",
    "dartness.company_listing_comparison",
}


def test_top_level_modules_are_registered_commands() -> None:
    root = Path("src/dartness")
    files = [p for p in root.glob("*.py") if p.name != "__init__.py"]
    commands = {name for name in COMMANDS if name.count(".") == 1}
    assert {f"dartness.{p.stem}" for p in files} == commands | {"dartness.subagent_handoff"}
    for file in files:
        nodes = ast.parse(file.read_text()).body
        assert any(isinstance(node, ast.FunctionDef) and node.name == "main" for node in nodes), (
            file
        )


def assert_packages(graph: Mapping[str, set[str]]) -> None:
    for package in sorted(SHARED | FEATURES):
        origins = {module for module in graph if matches(module, {package})}
        assert_boundary(graph, origins, COMMANDS | (FEATURES - {package}))


def test_reusable_packages_do_not_import_execution_commands() -> None:
    graph = repository_graph()
    assert SHARED | FEATURES | COMMANDS <= graph.keys()
    assert_packages(graph)


@pytest.mark.parametrize(
    "origin,source,blocked",
    [
        ("dartness.debt.store", "from .. import cash as feature", "dartness.cash"),
        ("dartness.cash.verification.viewer", "from ...debt import model", "dartness.debt"),
        (
            "dartness.debt.model",
            "from ..review import cash_cell_handoff",
            "dartness.review.cash_cell_handoff",
        ),
        (
            "dartness.companies.universe",
            "from .. import query_intake_cli",
            "dartness.query_intake_cli",
        ),
        (
            "dartness.cash.workflows.intake",
            "def f():\n    import dartness.helper",
            "dartness.dart_smoke",
        ),
    ],
)
def test_checker_blocks_imports_across_features_and_into_commands(
    origin: str, source: str, blocked: str
) -> None:
    graph = {
        origin: imports(origin, source),
        "dartness.helper": {"dartness.dart_smoke"},
    }
    with pytest.raises(AssertionError) as caught:
        assert_packages(graph)
    trail = str(caught.value).splitlines()[0].split(" -> ")
    assert trail[0] == origin
    assert matches(trail[-1], {blocked})


def test_checker_follows_the_package_initializer_of_an_indirect_dependency(tmp_path: Path) -> None:
    bridge = tmp_path / "dartness" / "bridge"
    bridge.mkdir(parents=True)
    (bridge / "__init__.py").write_text("from .. import cash")
    (bridge / "types.py").touch()
    (tmp_path / "dartness" / "debt.py").write_text("import dartness.bridge.types")
    with pytest.raises(
        AssertionError,
        match=(r"dartness\.debt -> dartness\.bridge\.types -> dartness\.bridge -> dartness\.cash"),
    ):
        assert_packages(repository_graph(tmp_path))
