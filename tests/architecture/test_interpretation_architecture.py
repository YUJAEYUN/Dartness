"""Keep the source-selection boundary free of execution, collection and financial output."""

import ast
from pathlib import Path


def test_interpretation_boundary_imports_only_pure_validation_dependencies() -> None:
    allowed = {"hashlib", "json", "re", "collections.abc", "dataclasses", "typing", "urllib.parse"}
    for filename in ("interpretation.py", "interpretation_records.py"):
        tree = ast.parse((Path("src/dartness/review") / filename).read_text())
        imports = {
            node.module if isinstance(node, ast.ImportFrom) else alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }
        assert imports <= allowed | {"dartness.review.interpretation_records"}, (
            "Run tools/collect data outside the response validation boundary"
        )


def test_native_handoff_has_no_agent_or_network_execution_dependency() -> None:
    tree = ast.parse(Path("src/dartness/subagent_handoff.py").read_text())
    allowed = {
        "argparse",
        "hashlib",
        "json",
        "dataclasses",
        "pathlib",
        "dartness.review.interpretation",
    }
    imports = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert imports <= allowed, "The native parent invokes agents; handoff only reads/writes packets"
