"""Preserve the physical cells of a quarterly change table and its supporting tables."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Cell:
    tag: str
    rowspan: int
    colspan: int
    parts: tuple[str | Table, ...]
    group: str

    @property
    def text(self) -> str:
        # This is a readable summary only. Binding also compares the complete structure.
        return "\n".join(p if isinstance(p, str) else p.text for p in self.parts)


@dataclass(frozen=True)
class Table:
    rows: tuple[tuple[Cell, ...], ...]

    @property
    def text(self) -> str:
        return "\n".join(" | ".join(cell.text for cell in row) for row in self.rows)

    @property
    def empty(self) -> bool:
        return not any(cell.text.strip() for row in self.rows for cell in row)

    @property
    def merged(self) -> bool:
        return any((c.rowspan, c.colspan) != (1, 1) for row in self.rows for c in row)

    @property
    def nested(self) -> bool:
        return any(isinstance(p, Table) for row in self.rows for c in row for p in c.parts)

    def check_grid(self) -> None:
        """Check coverage without copying values into the cells covered by spans."""
        if not self.rows:
            raise ValueError("nested_errata_table")
        width = sum(c.colspan for c in self.rows[0])
        if not 1 <= width <= 32:
            raise ValueError("merged_errata_cell")
        until = [0] * width
        for index, row in enumerate(self.rows):
            if not row or (
                index and row[0].group != self.rows[index - 1][0].group and max(until) > index
            ):
                raise ValueError("merged_errata_cell")
            column = 0
            for cell in row:
                while column < width and until[column] > index:
                    column += 1
                end = column + cell.colspan
                bottom = index + cell.rowspan
                if (
                    end > width
                    or bottom > len(self.rows)
                    or any(v > index for v in until[column:end])
                ):
                    raise ValueError("merged_errata_cell")
                until[column:end] = [bottom] * cell.colspan
                column = end
            if min(until) <= index:
                raise ValueError("merged_errata_cell")


@dataclass(frozen=True)
class ErrataDetails:
    changes: Table
    appendix: tuple[str | Table, ...]

    def to_dict(self) -> dict[str, object]:
        return {"changes": _rows(self.changes), "appendix": _content(self.appendix)}


def _content(parts: tuple[str | Table, ...]) -> list[object]:
    return [part if isinstance(part, str) else _rows(part) for part in parts]


def _rows(table: Table) -> list[list[dict[str, object]]]:
    return [
        [
            {
                "group": c.group,
                "tag": c.tag,
                "rowspan": c.rowspan,
                "colspan": c.colspan,
                "parts": _content(c.parts),
            }
            for c in row
        ]
        for row in table.rows
    ]


def _check_spacers(cell: Cell) -> None:
    # A one-cell blank separator is evidence too. Retain its exact place in both trees.
    for index, part in enumerate(cell.parts):
        if not isinstance(part, Table) or not part.empty:
            continue
        if index == 0 or index + 1 == len(cell.parts):
            raise ValueError("nested_errata_table")
        adjacent = (cell.parts[index - 1], cell.parts[index + 1])
        if (
            len(part.rows) != 1
            or len(part.rows[0]) != 1
            or part.merged
            or not all(isinstance(t, Table) and not t.empty for t in adjacent)
        ):
            raise ValueError("nested_errata_table")


def span(attrs: list[tuple[str, str | None]], name: str) -> int:
    values = [v for k, v in attrs if k == name]
    if not values:
        return 1
    if len(values) != 1 or not re.fullmatch("[1-8]", values[0] or ""):
        raise ValueError("merged_errata_cell")
    return int(values[0] or "")


def _check_shared_reason(table: Table) -> None:
    """Only the flag and reason can explicitly cover all changes together."""
    if table.nested:
        raise ValueError("nested_errata_table")
    length = len(table.rows) - 1
    for i, row in enumerate(table.rows):
        for j, cell in enumerate(row):
            height = length if i == 1 and j in (1, 2) else 1
            if (cell.rowspan, cell.colspan) != (height, 1):
                raise ValueError("merged_errata_cell")
    table.check_grid()


def change_rows(table: Table) -> tuple[tuple[str, ...], ...]:
    rows = table.rows[1:]
    if not rows:
        raise ValueError("incomplete_errata_changes")
    merged = table.merged
    if merged:
        _check_shared_reason(table)
    changes = []
    for index, row in enumerate(rows):
        if merged and index:
            row = (*row[:1], *rows[0][1:3], *row[1:])
        for cell in row:
            _check_spacers(cell)
        if len(row) != 5 or any(not cell.text.strip() for cell in row):
            raise ValueError("incomplete_errata_changes")
        changes.append(tuple(cell.text for cell in row))
    return tuple(changes)


def read_details(
    kind: str, table: Table, appendix: tuple[str | Table, ...]
) -> ErrataDetails | None:
    if not (
        table.nested or table.merged or any(isinstance(p, Table) and p.merged for p in appendix)
    ):
        return None
    if kind != "분기보고서":
        raise ValueError("nested_errata_table" if table.nested else "merged_errata_cell")
    for part in appendix:
        if isinstance(part, Table):
            part.check_grid()
            if part.empty:
                raise ValueError("incomplete_errata_changes")
    # Header wording and the location column use the existing whitespace comparison.
    rows = tuple(
        tuple(
            replace(cell, parts=("".join(cell.text.split()),)) if not i or not j else cell
            for j, cell in enumerate(row)
        )
        for i, row in enumerate(table.rows)
    )
    return ErrataDetails(Table(rows), appendix)
