"""Bounded parsers for observed DART body options and errata tables; no JS execution."""

import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qs

from dartness.corrections.details import Cell, ErrataDetails, Table, change_rows, read_details, span
from dartness.disclosures.document import read_display_date


def _decode(payload: bytes) -> str:
    if len(payload) > 2 * 1024 * 1024:
        raise ValueError("correction_page_too_large")
    try:
        return payload.decode("utf-8")
    except UnicodeError as error:
        raise ValueError("unsupported_correction_encoding") from error


def _compact(text: str) -> str:
    return "".join(text.split())


@dataclass(frozen=True)
class BodyEntry:
    receipt: str
    filed_on: date
    report_kind: str
    is_correction: bool
    label: str


class _Family(HTMLParser):
    def __init__(self, report_kind: str) -> None:
        super().__init__(convert_charrefs=True)
        self.report_kind = report_kind
        self.count = 0
        self.active = False
        self.option: dict[str, str | None] | None = None
        self.parts: list[str] = []
        self.companies: list[str] = []
        self.entries: list[BodyEntry] = []
        self.selected: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("select", "option", "span") and len(dict(attrs)) != len(attrs):
            raise ValueError("duplicate_body_attributes")
        data = dict(attrs)
        if tag == "span":
            match = re.match(r"openCorpInfoNew\('([0-9]{8})',", data.get("onclick") or "")
            if match:
                self.companies.append(match[1])
        if tag == "select":
            if self.active:
                raise ValueError("nested_body_history")
            if data.get("id") == "family":
                self.count += 1
                self.active = True
        elif tag == "option" and self.active:
            if self.option is not None:
                raise ValueError("body_option_boundary")
            self.option, self.parts = data, []

    def handle_data(self, data: str) -> None:
        if self.option is not None:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "option" and self.active:
            if self.option is None:
                raise ValueError("body_option_boundary")
            data = self.option
            raw = data.get("value") or ""
            if raw != "null":
                params = parse_qs(raw, keep_blank_values=True)
                if set(params) != {"rcpNo"} or len(params["rcpNo"]) != 1:
                    raise ValueError("body_receipt_required")
                receipt = params["rcpNo"][0]
                if not re.fullmatch(r"[0-9]{14}", receipt):
                    raise ValueError("body_receipt_required")
                label = _compact("".join(self.parts))
                kind = data.get("title")
                match = re.fullmatch(
                    r"([0-9]{4})\.([0-9]{2})\.([0-9]{2})(\[정정\])?" + self.report_kind, label
                )
                if match is None or kind != self.report_kind:
                    raise ValueError("unsupported_body_label")
                filed = date(int(match[1]), int(match[2]), int(match[3]))
                self.entries.append(BodyEntry(receipt, filed, kind, match[4] is not None, label))
                if "selected" in data:
                    self.selected.append(receipt)
            self.option = None
        elif tag == "select" and self.active:
            if self.option is not None:
                raise ValueError("body_option_boundary")
            self.active = False


def read_body_history(
    payload: bytes, corp_code: str, receipt: str, *, report_kind: str = "사업보고서"
) -> tuple[BodyEntry, ...]:
    if report_kind not in ("사업보고서", "반기보고서", "분기보고서"):
        raise ValueError("unsupported_body_kind")
    parser = _Family(report_kind)
    parser.feed(_decode(payload))
    parser.close()
    if parser.count != 1 or parser.active or not parser.entries:
        raise ValueError("body_history_required")
    if parser.companies != [corp_code]:
        raise ValueError("viewer_company_mismatch")
    if parser.selected != [receipt]:
        raise ValueError("selected_body_mismatch")
    if len({entry.receipt for entry in parser.entries}) != len(parser.entries):
        raise ValueError("duplicate_body_receipt")
    return tuple(parser.entries)


def _cell_text(parts: list[str | None], join_wraps: bool) -> str:
    """Keep source spaces. Only the viewer's explicit BR can interrupt a word or footnote."""
    result = []
    for index, part in enumerate(parts):
        if part is not None:
            result.append(part)
            continue
        if join_wraps and _is_wrap(parts, index):
            continue
        result.append(" ")
    return " ".join("".join(result).split())


def _is_wrap(parts: list[str | None], index: int) -> bool:
    left = parts[index - 1] if index else None
    right = parts[index + 1] if index + 1 < len(parts) else None
    if left and right:
        if (left[-1].isalpha() or left[-1] in ")/") and right[0].isalpha():
            return True
        if left[-1] in ".)" and right.startswith("(*"):
            return True
        if left[-1].isalpha() and right.startswith("(K-ICS)"):
            return True
    # The viewer also uses two consecutive BRs before a numbered footnote.
    if left is None and index >= 2:
        left = parts[index - 2]
    if right is None and index + 2 < len(parts):
        right = parts[index + 2]
    return bool(left and right and left[-1] in ".0123456789" and re.match(r"주[1-9]\)", right))


def _parts(raw: list[str | None | Table], join_wraps: bool) -> tuple[str | Table, ...]:
    """Keep leading, intervening and trailing prose in order around every table."""
    parts: list[str | Table] = []
    text: list[str | None] = []
    for part in raw:
        if isinstance(part, Table):
            if value := _cell_text(text, join_wraps):
                parts.append(value)
            parts.append(part)
            text = []
        else:
            text.append(part)
    if value := _cell_text(text, join_wraps):
        parts.append(value)
    return tuple(parts)


_TARGET = "1.정정대상공시서류:"
_FIRST = "2.정정대상공시서류의최초제출일:"
_HEADER = ("항목", "정정요구ㆍ명령관련여부", "정정사유", "정정전", "정정후")


def _check_nested(table: Table) -> None:
    table.check_grid()
    for row in table.rows:
        values = tuple(_compact(cell.text) for cell in row)
        if values == _HEADER or values[0] in (_TARGET, _FIRST):
            raise ValueError("nested_errata_table")
        if len(row) == 1 and read_display_date(row[0].text) is not None:
            raise ValueError("nested_errata_table")


class _OpenTable:
    def __init__(self, detail: bool) -> None:
        self.detail = detail
        self.rows: list[tuple[Cell, ...]] = []
        self.row: list[Cell] | None = None
        self.parts: list[str | None | Table] | None = None
        self.tag = ""
        self.group = ""
        self.groups: set[str] = set()
        self.changes = False

    def start(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("thead", "tbody"):
            if self.group or self.row is not None or tag in self.groups:
                raise ValueError("errata_row_boundary")
            if self.rows and (tag == "thead" or not self.groups):
                raise ValueError("errata_row_boundary")
            self.groups.add(tag)
            self.group = tag
        elif tag == "tr":
            if self.row is not None or (self.groups and not self.group):
                raise ValueError("errata_row_boundary")
            self.row = []
        elif tag in ("td", "th"):
            if self.row is None or self.parts is not None:
                raise ValueError("errata_cell_boundary")
            self.height = span(attrs, "rowspan")
            self.width = span(attrs, "colspan")
            self.parts, self.tag = [], tag
        elif tag not in ("span", "p", "col", "colgroup"):
            raise ValueError("unsupported_errata_markup")

    def end(self, tag: str, join_wraps: bool) -> None:
        if tag in ("thead", "tbody"):
            if self.group != tag or self.row is not None:
                raise ValueError("errata_row_boundary")
            self.group = ""
        elif tag in ("td", "th"):
            if self.parts is None or self.row is None or tag != self.tag:
                raise ValueError("errata_cell_boundary")
            join = join_wraps and (self.detail or self.changes and len(self.row) in (2, 3, 4))
            cell = Cell(tag, self.height, self.width, _parts(self.parts, join), self.group)
            self.row.append(cell)
            self.parts = None
        elif tag == "tr":
            if self.row is None or self.parts is not None:
                raise ValueError("errata_cell_boundary")
            if not self.rows:
                self.changes = tuple(_compact(cell.text) for cell in self.row) == _HEADER
            self.rows.append(tuple(self.row))
            self.row = None


class _ErrataTables(HTMLParser):
    def __init__(self, native: bool, join_wrapped_text: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.native = native
        self.join_wraps = join_wrapped_text and not native
        self.tables: list[Table] = []
        self.stack: list[_OpenTable] = []
        self.changes: list[Table] = []
        self.appendix: list[str | None | Table] = []
        self.heading: list[str] | None = None
        self.headings: list[str] = []
        self.tables_before_heading = 0

    def _start_table(self) -> None:
        if self.stack:
            parent = self.stack[-1]
            if (
                len(self.stack) != 1
                or not parent.changes
                or parent.parts is None
                or parent.row is None
                or len(parent.row) not in (3, 4)
            ):
                raise ValueError("nested_errata_table")
        self.stack.append(_OpenTable(detail=bool(self.stack or self.changes)))

    def _end_table(self) -> None:
        if not self.stack or self.stack[-1].row is not None or self.stack[-1].group:
            raise ValueError("errata_table_boundary")
        current = self.stack.pop()
        table = Table(tuple(current.rows))
        if self.stack:
            _check_nested(table)
            parts = self.stack[-1].parts
            assert parts is not None
            parts.append(table)
            return
        if current.changes:
            self.changes.append(table)
        elif self.changes:
            self.appendix.append(table)
        elif table.merged:
            raise ValueError("merged_errata_cell")
        self.tables.append(table)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = dict(attrs)
        if (tag == "p" and data.get("class") == "correction") or (self.native and tag == "title"):
            if self.heading is not None or self.stack:
                raise ValueError("nested_errata_heading")
            self.heading = []
        elif tag == "table":
            self._start_table()
        elif tag == "br":
            self._text(None)
        elif self.stack:
            self.stack[-1].start(tag, attrs)
        elif tag in ("tr", "td", "th"):
            raise ValueError("errata_cell_boundary")

    def _text(self, data: str | None) -> None:
        if self.stack:
            parts = self.stack[-1].parts
            if parts is not None:
                parts.append(data)
            elif data and data.strip():
                raise ValueError("errata_cell_boundary")
        elif self.changes:
            self.appendix.append(data)

    def handle_data(self, data: str) -> None:
        self._text(data)
        if self.heading is not None:
            self.heading.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("p", "title") and self.heading is not None:
            self.headings.append(_compact("".join(self.heading)))
            self.tables_before_heading = len(self.tables)
            self.heading = None
        elif tag == "table":
            self._end_table()
        elif self.stack:
            self.stack[-1].end(tag, self.join_wraps)
        elif tag in ("tr", "td", "th"):
            raise ValueError("errata_cell_boundary")


@dataclass(frozen=True)
class ErrataObservation:
    corrected_on: date
    first_submitted_on: date
    report_kind: str
    changes: tuple[tuple[str, ...], ...]
    first_submission_locator: str
    report_month: str | None = None
    details: ErrataDetails | None = None

    def check_listing(self, original: str, correction: str) -> None:
        if self.report_month is None:
            return
        target = (self.report_kind, self.report_month)
        if _target(original) != target or _target(correction) != (
            "[기재정정]" + self.report_kind,
            self.report_month,
        ):
            raise ValueError("report_period_mismatch")


def _target(title: str) -> tuple[str, str | None]:
    """Keep unsupported suffixes intact so they cannot match the requested kind."""
    match = re.fullmatch(r"([^()]+?) ?\(((?!0000)[0-9]{4}\.(?:0[1-9]|1[0-2]))\)", title)
    if match is None:
        return title, None
    return match[1], match[2]


def read_errata(
    payload: bytes, *, native: bool = False, join_wrapped_text: bool = False
) -> ErrataObservation:
    parser = _ErrataTables(native, join_wrapped_text)
    parser.feed(_decode(payload))
    parser.close()
    if parser.headings != ["정정신고(보고)"] or parser.heading is not None:
        raise ValueError("errata_heading_required")
    if parser.stack:
        raise ValueError("incomplete_errata_table")
    rows = [
        (i, j, tuple(cell.text for cell in row))
        for i, table in enumerate(parser.tables, 1)
        for j, row in enumerate(table.rows, 1)
    ]
    targets = [
        ((i, j), row[1]) for i, j, row in rows if len(row) == 2 and _compact(row[0]) == _TARGET
    ]
    first = [(i, j, row[1]) for i, j, row in rows if len(row) == 2 and _compact(row[0]) == _FIRST]
    dates = [
        ((i, j), value)
        for i, j, row in rows
        if len(row) == 1 and (value := read_display_date(row[0])) is not None
    ]
    if len(targets) != 1 or len(first) != 1 or len(dates) != 1 or len(parser.changes) != 1:
        raise ValueError("missing_or_ambiguous_errata_fields")
    date_position, corrected = dates[0]
    target_position, title = targets[0]
    if date_position[0] <= parser.tables_before_heading or date_position >= target_position:
        raise ValueError("missing_or_ambiguous_errata_fields")
    table = parser.changes[0]
    i, j, text = first[0]
    submitted = read_display_date(text)
    if submitted is None:
        raise ValueError("explicit_errata_date_required")
    kind, month = _target(title)
    return ErrataObservation(
        corrected,
        submitted,
        kind,
        change_rows(table),
        f"table[{i}]/tr[{j}]/td[2]",
        month,
        read_details(kind, table, _parts(parser.appendix, parser.join_wraps)),
    )
