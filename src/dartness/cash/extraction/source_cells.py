"""Bounded source nodes and logical cells; no financial interpretation or text rewriting."""

import hashlib
from dataclasses import asdict, dataclass
from html import unescape
from html.parser import HTMLParser

type CellAttributes = dict[int, tuple[tuple[str, str | None], ...]]


@dataclass(frozen=True)
class SourceNode:
    id: int
    text: str
    start: int
    end: int
    table: int | None
    row: int | None
    column: int | None
    rowspan: int
    colspan: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class _Source(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.text = text
        self.lines = [0]
        for line in text.split("\n")[:-1]:
            self.lines.append(self.lines[-1] + len(line) + 1)
        self.nodes: list[SourceNode] = []
        self.attributes: CellAttributes = {}
        self.tables: list[tuple[int, int]] = []
        self.table: int | None = None
        self.table_start = 0
        self.row = -1
        self.row_open = False
        self.occupied: dict[tuple[int, int], int] = {}
        self.active: tuple[str, int, int | None, int | None, int, int] | None = None
        self.parts: list[str] = []

    def position(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "iframe"):
            raise ValueError("unsupported_executable_source")
        if tag == "table":
            if self.table is not None or self.active is not None or len(self.tables) >= 32:
                raise ValueError("nested_or_excess_tables")
            self.table = len(self.tables)
            self.table_start = self.position()
            self.row, self.row_open, self.occupied = -1, False, {}
        elif tag == "tr":
            if self.table is None or self.row_open or self.active is not None:
                raise ValueError("invalid_source_row")
            self.row += 1
            if self.row >= 1000:
                raise ValueError("source_row_limit")
            self.row_open = True
        elif tag in ("td", "te", "th"):
            if self.table is None or not self.row_open or self.active is not None:
                raise ValueError("invalid_source_cell")
            if len({key for key, _ in attrs}) != len(attrs):
                raise ValueError("duplicate_cell_attributes")
            self.attributes[len(self.nodes)] = tuple(attrs)
            data = dict(attrs)
            spans = []
            for key in ("rowspan", "colspan"):
                raw = data.get(key, "1")
                if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
                    raise ValueError("invalid_cell_span")
                value = int(raw) if len(raw) <= 2 else 0
                if not 1 <= value <= 32:
                    raise ValueError("invalid_cell_span")
                spans.append(value)
            height, width = spans
            column = 0
            while (self.row, column) in self.occupied:
                column += 1
            if column + width > 64 or self.row + height > 1000:
                raise ValueError("source_grid_limit")
            for r in range(self.row, self.row + height):
                for c in range(column, column + width):
                    if (r, c) in self.occupied:
                        raise ValueError("overlapping_cell_span")
                    self.occupied[r, c] = len(self.nodes)
            self.active = (tag, self.position(), self.row, column, height, width)
            self.parts = []
        elif tag in ("p", "title") and self.active is None:
            self.active = (tag, self.position(), None, None, 1, 1)
            self.parts = []

    def handle_endtag(self, tag: str) -> None:
        if self.active is not None and tag == self.active[0]:
            _, start, row, column, height, width = self.active
            end = self.text.find(">", self.position()) + 1
            if not end:
                raise ValueError("incomplete_source_node")
            self.nodes.append(
                SourceNode(
                    len(self.nodes),
                    "".join(self.parts).strip(),
                    start,
                    end,
                    self.table,
                    row,
                    column,
                    height,
                    width,
                )
            )
            if len(self.nodes) > 5000:
                raise ValueError("source_node_limit")
            self.active = None
            self.parts = []
        elif tag in ("td", "te", "th"):
            raise ValueError("mismatched_source_cell")
        elif tag == "tr":
            if not self.row_open or self.active is not None:
                raise ValueError("incomplete_source_row")
            self.row_open = False
        elif tag == "table":
            if self.table is None or self.row_open or self.active is not None:
                raise ValueError("incomplete_source_table")
            if any(r > self.row for r, _ in self.occupied):
                raise ValueError("dangling_rowspan")
            self.tables.append((self.table_start, self.position() + len("</table>")))
            self.table = None

    def handle_data(self, data: str) -> None:
        if self.active is not None:
            self.parts.append(data)
        elif data.strip():
            start = self.position()
            end = self.text.find("<", start)
            if end == -1:
                end = len(self.text)
            if unescape(self.text[start:end]).strip() != data.strip():
                raise ValueError("ambiguous_source_text_node")
            if len(self.nodes) >= 5000:
                raise ValueError("source_node_limit")
            self.nodes.append(
                SourceNode(len(self.nodes), data.strip(), start, end, self.table, None, None, 1, 1)
            )

    def unknown_decl(self, data: str) -> None:
        raise ValueError("unsupported_source_declaration")


def source_grid(text: str) -> tuple[tuple[SourceNode, ...], CellAttributes]:
    """Keep original cell attributes separate from the stable agent node catalogue."""
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 256 * 1024:
        raise ValueError("bounded_cell_source_required")
    parser = _Source(text)
    parser.feed(text)
    parser.close()
    if parser.active is not None or parser.table is not None or parser.row_open:
        raise ValueError("incomplete_cell_source")
    if not parser.nodes or not parser.tables:
        raise ValueError("source_nodes_missing")
    return tuple(parser.nodes), parser.attributes


def source_nodes(text: str) -> tuple[SourceNode, ...]:
    return source_grid(text)[0]


def source_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
