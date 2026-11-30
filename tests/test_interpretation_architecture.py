"""Keep the source-selection boundary free of execution, collection and financial output."""

import ast
from pathlib import Path


def test_interpretation_boundary_imports_only_pure_validation_dependencies() -> None:
    source = Path("src/dartness/interpretation.py").read_text()
    tree = ast.parse(source)
    allowed = {"hashlib", "json", "re", "collections.abc", "dataclasses", "typing", "urllib.parse"}
    imports = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert imports <= allowed, "Run tools/collect data outside the response validation boundary"
