"""Read static dependencies without executing application code."""

import ast
from collections.abc import Mapping
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path("src")
FEATURES = {"dartness.cash", "dartness.debt"}
SHARED = {
    "dartness.disclosures",
    "dartness.companies",
    "dartness.corrections",
    "dartness.finance",
    "dartness.query.contract",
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
            for target in sorted(graph.get(module, set())):
                assert not matches(target, forbidden), " -> ".join((*trail, target))
                pending.append((target, (*trail, target)))


def repository_graph(root: Path = ROOT) -> dict[str, set[str]]:
    paths = {
        ".".join(path.relative_to(root).with_suffix("").parts).removesuffix(".__init__"): path
        for path in (root / "dartness").rglob("*.py")
    }
    graph = {
        module: imports(module, path.read_text(), package=path.name == "__init__.py")
        for module, path in paths.items()
    }
    # Loading a submodule also executes its package's __init__.py.
    for module, targets in graph.items():
        parent = module.rpartition(".")[0]
        if parent in graph:
            targets.add(parent)
    return graph
