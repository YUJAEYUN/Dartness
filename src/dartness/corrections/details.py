"""Preserve the physical cells of a quarterly change table and its supporting tables."""

from __future__ import annotations

import re
from collections.abc import Iterator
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


def _check_spacers(parts: tuple[str | Table, ...]) -> None:
    # A one-cell blank separator is evidence too. Retain its exact place in both trees.
    for index, part in enumerate(parts):
        if not isinstance(part, Table) or not part.empty:
            continue
        if index == 0 or index + 1 == len(parts):
            raise ValueError("nested_errata_table")
        adjacent = (parts[index - 1], parts[index + 1])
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
    if len(values) != 1 or not re.fullmatch("[1-9][0-9]?", values[0] or ""):
        raise ValueError("merged_errata_cell")
    return int(values[0] or "")


def _shared_prefix(row: tuple[Cell, ...]) -> tuple[int, int]:
    """The before/after cells must both be physically present on every change."""
    if len(row) != 5 or any(c.colspan != 1 for c in row):
        raise ValueError("merged_errata_cell")
    height = row[2].rowspan
    shared = tuple(i for i, cell in enumerate(row) if cell.rowspan > 1)
    if shared not in ((), (2,), (1, 2), (0, 1, 2)) or any(row[i].rowspan != height for i in shared):
        raise ValueError("merged_errata_cell")
    return 3 - len(shared), height


def _grouped_rows(table: Table) -> Iterator[tuple[Cell, ...]]:
    """Read only explicit spans. Keep the unexpanded source rows in ErrataDetails."""
    if table.nested:
        raise ValueError("nested_errata_table")
    table.check_grid()
    if any(c.rowspan != 1 or c.colspan != 1 for c in table.rows[0]):
        raise ValueError("merged_errata_cell")
    index = 1
    while index < len(table.rows):
        row = table.rows[index]
        if len(row) == 1 and row[0].colspan == 5:
            if row[0].rowspan != 1 or not row[0].text or index + 1 == len(table.rows):
                raise ValueError("incomplete_errata_changes")
            index += 1
            continue
        start, height = _shared_prefix(row)
        yield row
        for current in table.rows[index + 1 : index + height]:
            if any(c.rowspan != 1 or c.colspan != 1 for c in current):
                raise ValueError("merged_errata_cell")
            yield (*current[:start], *row[start:3], *current[start:])
        index += height


def change_rows(table: Table) -> tuple[tuple[str, ...], ...]:
    if len(table.rows) < 2:
        raise ValueError("incomplete_errata_changes")
    changes = []
    rows = _grouped_rows(table) if table.merged else iter(table.rows[1:])
    for row in rows:
        for cell in row:
            _check_spacers(cell.parts)
        if len(row) != 5 or any(not cell.text.strip() for cell in row):
            raise ValueError("incomplete_errata_changes")
        changes.append(tuple(cell.text for cell in row))
    return tuple(changes)


def read_details(
    kind: str, table: Table, appendix: tuple[str | Table, ...]
) -> ErrataDetails | None:
    if not (
        table.nested
        or table.merged
        or (kind == "분기보고서" and appendix)
        or any(isinstance(p, Table) and p.merged for p in appendix)
    ):
        return None
    if kind != "분기보고서":
        raise ValueError("nested_errata_table" if table.nested else "merged_errata_cell")
    for part in appendix:
        if isinstance(part, Table):
            part.check_grid()
    _check_spacers(appendix)
    # Header wording and the location column use the existing whitespace comparison.
    rows = tuple(
        tuple(
            replace(cell, parts=("".join(cell.text.split()),))
            if not i or (not j and len(row) >= 3)
            else cell
            for j, cell in enumerate(row)
        )
        for i, row in enumerate(table.rows)
    )
    return ErrataDetails(Table(rows), appendix)


def same_rendering(native: object, web: object, unwrapped: object) -> bool:
    """Allow individual viewer breaks to represent either a space or a line wrap."""
    if native == web or native == unwrapped:
        return True
    if isinstance(native, str) and isinstance(web, str) and isinstance(unwrapped, str):
        return _same_text(native, web, unwrapped)
    if isinstance(native, dict) and isinstance(web, dict) and isinstance(unwrapped, dict):
        if native.keys() != web.keys() or web.keys() != unwrapped.keys():
            return False
        return all(same_rendering(native[k], web[k], unwrapped[k]) for k in native)
    if (
        isinstance(native, list | tuple)
        and isinstance(web, list | tuple)
        and isinstance(unwrapped, list | tuple)
    ):
        return len(native) == len(web) == len(unwrapped) and all(
            same_rendering(*items) for items in zip(native, web, unwrapped, strict=True)
        )
    return False


def _same_text(native: str, web: str, unwrapped: str) -> bool:
    i = j = 0
    for char in web:
        if char == " " and unwrapped[j : j + 1] != char:
            if native[i : i + 1] == char:
                i += 1
            continue
        if native[i : i + 1] != char or unwrapped[j : j + 1] != char:
            return False
        i += 1
        j += 1
    return i == len(native) and j == len(unwrapped)
