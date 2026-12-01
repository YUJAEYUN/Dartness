"""Guard the native reader's executable tool configuration, not model behavior."""

from pathlib import Path


def test_claude_reader_exposes_read_without_execution_or_extension_fields() -> None:
    text = Path(".claude/agents/dart-reader.md").read_text(encoding="utf-8")
    opening, frontmatter, instructions = text.split("---", 2)
    assert opening == ""
    # Deliberately fixed scalar frontmatter: unexpected YAML fields/constructs,
    # duplicate keys, tool expansion and extension hooks must receive review.
    lines = frontmatter.strip().splitlines()
    assert len(lines) == 4
    assert lines[0] == "name: dart-reader"
    assert lines[1] == (
        "description: Read fixed DART handoff packets and return source-selection JSON "
        "without executing commands or modifying files."
    )
    assert lines[2] == "tools: Read"
    assert lines[3] == "model: inherit"
    assert instructions.strip()
