"""Executable role boundaries and counterexamples that prove the checker rejects violations."""

import ast
from collections.abc import Mapping
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = Path("src")
MODELS = {"dartness.cash.contract", "dartness.cash.result", "dartness.cash.evidence"}
ROLES = ("dartness.cash.extraction", "dartness.cash.verification")
FORBIDDEN = {
    "dartness.cash.workflows",
    "dartness.cash.checkpoint",
    "dartness.cash.workbook",
    "dartness.disclosures.client",
    "dartness.disclosures.viewer_client",
    "urllib.request",
    "urllib.error",
    "http.client",
    "socket",
    "subprocess",
    "pathlib",
    "os",
    "requests",
    "httpx",
}


def imports(module: str, source: str, *, package: bool = False) -> set[str]:
    """Resolve relative, conditional, local and package-member imports."""
    targets: set[str] = set()
    parent = module if package else module.rsplit(".", 1)[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = (
                resolve_name("." * node.level + (node.module or ""), parent)
                if node.level
                else node.module or ""
            )
            targets.add(base)
            targets.update(base + "." + alias.name for alias in node.names)
    return targets


def matches(module: str, prefixes: set[str]) -> bool:
    return any(module == prefix or module.startswith(prefix + ".") for prefix in prefixes)


def assert_boundary(graph: Mapping[str, set[str]], origins: set[str], forbidden: set[str]) -> None:
    for origin in sorted(origins):
        pending: list[tuple[str, tuple[str, ...]]] = [(origin, (origin,))]
        visited: set[str] = set()
        while pending:
            module, trail = pending.pop()
            if module in visited:
                continue
            visited.add(module)
            for target in graph.get(module, set()):
                assert not matches(target, forbidden), " -> ".join((*trail, target))
                pending.append((target, (*trail, target)))


def repository_graph() -> dict[str, set[str]]:
    paths = {
        ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"): path
        for path in (ROOT / "dartness").rglob("*.py")
    }
    return {
        module: imports(module, path.read_text(), package=path.name == "__init__.py")
        for module, path in paths.items()
    }


def test_cash_models_do_not_depend_on_execution_or_parsing() -> None:
    # ARCH-001: transitively keep result/evidence contracts independent of implementations.
    graph = repository_graph()
    assert MODELS <= graph.keys()
    assert_boundary(graph, MODELS, FORBIDDEN | set(ROLES) | {"dartness.interpretation"})


def assert_collection_boundary(graph: Mapping[str, set[str]]) -> None:
    packages = {"dartness.disclosures", "dartness.companies"}
    # Importing either command also runs the root package initializer.
    shared = {"dartness", "dartness.filing_tools"}
    evaluation = "dartness.dart_collect"
    assert packages | shared | {evaluation} <= graph.keys()
    shared.update(module for module in graph if matches(module, packages))
    # The evaluation collector also gathers cash rows. Keep it out of generic collection.
    assert_boundary(graph, shared, {"dartness.cash", evaluation})
    assert_boundary(graph, {evaluation}, {"dartness.cash"})


def test_shared_disclosures_and_companies_do_not_depend_on_cash() -> None:
    # ARCH-002: collection must remain reusable regardless of the financial question.
    assert_collection_boundary(repository_graph())


@pytest.mark.parametrize(
    "origin,source,forbidden",
    [
        ("dartness", "from . import cash", "dartness.cash"),
        ("dartness.disclosures.history", "import dartness.cash.contract", "dartness.cash"),
        ("dartness.companies.universe", "import dartness.helper", "dartness.cash"),
        ("dartness.filing_tools", "from . import cash as feature", "dartness.cash"),
        ("dartness.filing_tools", "from .dart_collect import api_cash", "dartness.dart_collect"),
        ("dartness.dart_collect", "def read():\n    import dartness.helper", "dartness.cash"),
    ],
)
def test_checker_rejects_feature_dependencies_in_collection(
    origin: str, source: str, forbidden: str
) -> None:
    graph: dict[str, set[str]] = {
        "dartness": set(),
        "dartness.disclosures": set(),
        "dartness.companies": set(),
        "dartness.filing_tools": {"dartness.disclosures.history"},
        "dartness.dart_collect": {"dartness.disclosures.history"},
        "dartness.helper": {"dartness.cash.contract"},
    }
    graph[origin] = imports(origin, source, package=origin == "dartness")
    with pytest.raises(AssertionError) as caught:
        assert_collection_boundary(graph)
    trail = str(caught.value).splitlines()[0].split(" -> ")
    assert trail[0] == origin
    assert matches(trail[-1], {forbidden})


def test_extraction_and_verification_do_not_import_workflows_or_io() -> None:
    # ARCH-003: supplied bytes and injected callbacks do not require concrete IO imports.
    graph = repository_graph()
    for role in ROLES:
        origins = {m for m in graph if matches(m, {role})}
        assert origins, role
        assert_boundary(graph, origins, FORBIDDEN)


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import dartness.disclosures.client as transport", "dartness.disclosures.client"),
        ("from dartness.disclosures import client as transport", "dartness.disclosures.client"),
        ("from ..disclosures import client", "dartness.disclosures.client"),
        ("def read():\n    import urllib.request", "urllib.request"),
        ("from urllib import request as http", "urllib.request"),
        ("if TYPE_CHECKING:\n    from pathlib import Path", "pathlib"),
    ],
)
def test_checker_rejects_direct_relative_aliased_and_local_io(source: str, expected: str) -> None:
    graph = {"dartness.cash.result": imports("dartness.cash.result", source)}
    with pytest.raises(AssertionError, match=expected):
        assert_boundary(graph, {"dartness.cash.result"}, FORBIDDEN)


def test_checker_rejects_indirect_io_with_the_dependency_path() -> None:
    graph = {
        "dartness.cash.result": {"dartness.cash.evidence"},
        "dartness.cash.evidence": {"dartness.disclosures.client"},
    }
    with pytest.raises(
        AssertionError,
        match=r"dartness.cash.result -> dartness.cash.evidence -> dartness.disclosures.client",
    ):
        assert_boundary(graph, {"dartness.cash.result"}, FORBIDDEN)


def test_checker_accepts_pure_shared_types_and_exact_module_prefixes() -> None:
    graph = {
        "dartness.cash.result": {"dartness.disclosures.types", "dartness.cash.workflows_notes"},
        "dartness.disclosures.types": {"dataclasses"},
    }
    assert_boundary(graph, {"dartness.cash.result"}, FORBIDDEN)
