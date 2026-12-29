"""Read cash in the verified annual legal-entity balance-sheet format."""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import groupby
from xml.etree import ElementTree

from dartness.cash.contract import CashEvidence, CashNeedsReview, CashQuery
from dartness.cash.extraction.source_cells import SourceNode, source_nodes
from dartness.cash.extraction.table import (
    CashCell,
    cash_table_review,
    conflicting_unit,
    declared_unit,
    is_krw_unit,
)
from dartness.disclosures.own_balance import own_issuer_and_unit
from dartness.finance.account_label import core_account_name
from dartness.finance.amounts import AmountInput

_TERM = r"제(?P<serial>[0-9]+)(?:\((?P<marker>당|전|전전)\))?기(?:기?말)?"
_HEADER = re.compile(_TERM)
_DECLARED_PERIOD = re.compile(
    rf"{_TERM}:?(?P<year>[0-9]{{4}})년(?P<month>[0-9]{{1,2}})월"
    r"(?P<day>[0-9]{1,2})일현재"
)
_ACCOUNT_HEADERS = {"과목", "계정과목", "구분"}
_HEADER_HINT = re.compile(
    r"제[0-9]+(?:\([^()]*\))?기|[0-9]{4}[년.]|재무상태표|현금흐름표|연결기준|회사명[:：]"
)
_RELATIVE_PERIOD = re.compile(r"(?:당|전전?)기(?:기?[초말])?")
_PERIOD_MARKERS = ("당", "전", "전전")
_AMOUNT_CELL_ATTRS = {"align", "valign", "width", "height", "rowspan", "colspan"}


@dataclass(frozen=True)
class _Statement:
    context: str
    unit: str
    periods: dict[date, SourceNode]
    cash_row: list[SourceNode]


def _compact(text: str) -> str:
    return "".join(text.split())


def _declared_periods(
    context: list[list[SourceNode]],
) -> dict[int, tuple[date, str | None]]:
    periods: dict[int, tuple[date, str | None]] = {}
    dates: set[date] = set()
    for row in context:
        if len(row) != 1:
            raise ValueError("기수와 기준일이 한 칸에 명시되어야 합니다")
        text = _compact(row[0].text)
        if not text:
            continue
        period = _DECLARED_PERIOD.fullmatch(text)
        if period is None:
            raise ValueError("명시된 기수와 기준일을 읽을 수 없습니다")
        serial = int(period["serial"])
        as_of = date(int(period["year"]), int(period["month"]), int(period["day"]))
        if serial in periods or as_of in dates:
            raise ValueError("기수나 기준일이 중복됩니다")
        periods[serial] = (as_of, period["marker"])
        dates.add(as_of)
    if not periods:
        raise ValueError("재무상태표의 기수와 기준일이 없습니다")
    serials = sorted(periods, reverse=True)
    if [periods[serial][0] for serial in serials] != sorted(dates, reverse=True):
        raise ValueError("기수 순서와 기준일 순서가 다릅니다")
    markers = dict(zip(serials, _PERIOD_MARKERS, strict=False))
    for serial, (as_of, marker) in periods.items():
        expected = markers.get(serial)
        if marker not in (None, expected):
            raise ValueError("당기·전기 표시와 기준일 순서가 다릅니다")
        periods[serial] = (as_of, expected)
    return periods


def _context(
    context: list[list[SourceNode]], caption: str | None
) -> tuple[dict[int, tuple[date, str | None]], str]:
    if len(context) < 2:
        raise ValueError("재무상태표의 기간·단위 표시가 없습니다")
    width = context[0][0].colspan
    if any(sum(node.colspan for node in row) != width for row in context) or any(
        node.rowspan != 1 for row in context for node in row
    ):
        raise ValueError("기간·단위 표의 병합 구조가 모호합니다")

    if caption is None and [_compact(node.text) for node in context[0]] != ["재무상태표"]:
        raise ValueError("법인 자체 재무상태표 제목을 확인할 수 없습니다")
    periods = _declared_periods(context[1:-1] if caption is None else context[:-1])
    issuer, declaration = own_issuer_and_unit([node.text for node in context[-1]])
    unit = declared_unit(declaration)
    if unit is None or re.search(r"단위[:：]", _compact(issuer)):
        raise ValueError("적용할 단위를 하나로 확인할 수 없습니다")
    if not is_krw_unit(unit):
        raise ValueError("명시된 단위가 지원하는 원화 단위와 다릅니다")
    return periods, unit


class AmbiguousPeriodColumns(ValueError):
    """The filing's period descriptions cannot identify a unique amount column."""


def _period_columns(
    header: list[SourceNode], declarations: dict[int, tuple[date, str | None]]
) -> dict[date, SourceNode]:
    if _compact(header[0].text) not in _ACCOUNT_HEADERS or header[0].colspan != 1:
        raise ValueError("금액 표의 첫 과목 열을 확인할 수 없습니다")
    starts_with_note = len(header) > 1 and _compact(header[1].text) == "주석"
    if starts_with_note and header[1].colspan != 1:
        raise ValueError("금액 표의 주석 열이 모호합니다")

    columns: dict[date, SourceNode] = {}
    for node in header[2 if starts_with_note else 1 :]:
        label = _HEADER.fullmatch(_compact(node.text))
        if label is None or node.colspan > 2:
            raise ValueError("금액 표의 기수 열을 확인할 수 없습니다")
        declaration = declarations.get(int(label["serial"]))
        if declaration is None:
            raise ValueError("기간 설명의 기수와 금액 열의 기수가 다릅니다")
        as_of, marker = declaration
        if as_of in columns or label["marker"] not in (None, marker):
            raise AmbiguousPeriodColumns("기간 설명과 금액 열의 대응이 모호합니다")
        columns[as_of] = node
    if len(columns) != len(declarations):
        raise ValueError("금액 표의 기수 열과 기준일을 모두 연결할 수 없습니다")
    return columns


def _separate_caption(nodes: tuple[SourceNode, ...]) -> tuple[str | None, int]:
    """Read a leading title paragraph or one-cell table, preserving source node offsets."""
    tables = {node.table for node in nodes if node.table is not None}
    outside = [node for node in nodes if node.row is None]
    if tables == {0, 1}:
        if not outside:
            return None, 0
        if (
            outside == [nodes[0]]
            and nodes[0].table is None
            and _compact(nodes[0].text) in ("재무상태표", "가.재무상태표")
        ):
            return nodes[0].text, 0
    if tables == {0, 1, 2} and not outside:
        title = nodes[0]
        if (
            title.table == 0
            and nodes[1].table == 1
            and title.row == 0
            and title.rowspan == title.colspan == 1
            and _compact(title.text) == "재무상태표"
        ):
            return title.text, 1
    raise ValueError("재무상태표 제목과 기간 표·금액 표를 확인할 수 없습니다")


def _competing_header(row: list[SourceNode]) -> bool:
    # A merged subheading can start in the account column. Keep ordinary account
    # names such as 당기법인세자산 distinct from a period marker on its own.
    cells = [_compact(node.text) for node in row]
    return (
        cells[0] in _ACCOUNT_HEADERS
        or _RELATIVE_PERIOD.fullmatch(cells[0]) is not None
        or any(_RELATIVE_PERIOD.search(cell) for cell in cells[1:])
        or any(_HEADER_HINT.search(cell) for cell in cells)
    )


def _verify_header(section: str, amounts: list[list[SourceNode]]) -> None:
    def tag(node: SourceNode) -> str:
        return section[node.start : node.start + 3].lower()

    if (
        not amounts
        or amounts[0][0].row != 0
        or {tag(node) for node in amounts[0]} not in ({"<th"}, {"<td"})
        or any(node.rowspan != 1 for node in amounts[0])
    ):
        raise ValueError("금액 표의 명시된 머리글을 확인할 수 없습니다")
    for row in amounts[1:]:
        if any(tag(node) == "<th" for node in row) or _competing_header(row):
            raise ValueError("여러 머리글이 있는 금액 표는 지원하지 않습니다")


def _statement(section: str) -> _Statement:
    nodes = source_nodes(section)
    caption, first = _separate_caption(nodes)

    def rows(table: int) -> list[list[SourceNode]]:
        cells = (node for node in nodes if node.table == table and node.row is not None)
        return [list(row) for _, row in groupby(cells, key=lambda node: node.row)]

    context, amounts = rows(first), rows(first + 1)
    declarations, unit = _context(context, caption)
    if conflicting_unit((node.text for node in nodes), unit):
        raise ValueError("선정한 표에 다른 단위가 표시되어 있습니다")
    _verify_header(section, amounts)
    header = amounts[0]
    periods = _period_columns(header, declarations)
    cash_rows = [row for row in amounts[1:] if core_account_name(row[0].text) == "현금및현금성자산"]
    if len(cash_rows) != 1:
        raise ValueError("현금및현금성자산 행을 하나로 확인할 수 없습니다")
    cash_row = cash_rows[0]
    if len(cash_row) != sum(node.colspan for node in header) or any(
        node.column != column
        or node.rowspan != 1
        or node.colspan != 1
        or section[node.start : node.start + 3].lower() not in ("<td", "<te")
        for column, node in enumerate(cash_row)
    ):
        raise ValueError("현금 행의 칸과 금액 머리글을 연결할 수 없습니다")
    raw_context = "\n".join(node.text for node in nodes if node.table != first + 1)
    return _Statement(raw_context, unit, periods, cash_row)


def own_statement_dates(section: str) -> tuple[date, ...]:
    """Return the dates explicitly bound to the standalone balance-sheet headers."""
    return tuple(_statement(section).periods)


def _require_plain_amount_cell(section: str, value: SourceNode) -> None:
    try:
        cell = ElementTree.fromstring(section[value.start : value.end])
    except ElementTree.ParseError as error:
        raise ValueError("현금 금액 칸의 원문을 확인할 수 없습니다") from error
    if (
        cell.tag.lower() != "td"
        or len(cell) != 0
        or (cell.text or "").strip() != value.text
        or any(
            attribute.lower() not in _AMOUNT_CELL_ATTRS
            and not (attribute.lower() == "usermark" and content.strip() in {"F-BT10", "F-10"})
            for attribute, content in cell.attrib.items()
        )
    ):
        raise ValueError("현금 금액 칸의 별도 속성이나 형식을 확인할 수 없습니다")


def read_own_statement_cell(
    query: CashQuery, section: str, evidence: CashEvidence, checked_at: datetime
) -> CashCell | CashNeedsReview:
    """Verify one cash cell inside a source-verified legal-entity statement."""
    if not isinstance(checked_at, datetime) or checked_at.utcoffset() is None:
        raise ValueError("timezone-aware check time required")
    if query.scope != "standalone":
        return cash_table_review(
            query, "basis_unavailable", checked_at, evidence, "요청 범위와 법인 자체 표가 다릅니다"
        )
    try:
        statement = _statement(section)
        header = statement.periods.get(query.as_of)
        if header is None:
            return cash_table_review(
                query, "period_unavailable", checked_at, evidence, "요청한 기준일의 열이 없습니다"
            )
        assert header.column is not None  # Verified source row cells have logical columns.
        cells = [
            cell
            for cell in statement.cash_row[header.column : header.column + header.colspan]
            if cell.text.strip()
        ]
        if len(cells) != 1:
            raise ValueError("요청한 기준일 아래 현금 금액 칸이 비었거나 여러 개입니다")
        value = cells[0]
        _require_plain_amount_cell(section, value)
        source = AmountInput(value.text, statement.unit)
        location = replace(
            evidence,
            locator=f"{evidence.locator} / value=node[{value.id}] chars[{value.start}:{value.end}]",
            context=f"{statement.context}\n입력 범위: standalone; 선택 열: {header.text}",
        )
        return CashCell(source, location, (), header=_compact(header.text))
    except ValueError as error:
        return cash_table_review(query, "extraction_failed", checked_at, evidence, str(error))
