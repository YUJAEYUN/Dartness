"""Read cash from a preselected, simple balance-sheet HTML section."""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from functools import cached_property
from html.parser import HTMLParser
from itertools import chain, pairwise
from types import MappingProxyType

from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashResult,
    CashTableIssue,
    CashValue,
    ReviewReason,
    bases_for_scope,
)
from dartness.finance.account_label import core_account_name
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount

# DART document XML writes body cells as <TE> where HTML (e.g. KIND) uses <TD>.
_CELL_TAGS = ("td", "te", "th")
# Compared after outline markers and note references are removed (account_label.py).
_CASH_ACCOUNT = "현금및현금성자산"
_UNIT_MENTION = re.compile(r"(?:단위|(?<![a-z])unit)[:：]([^()]*)", re.IGNORECASE)


@dataclass(frozen=True)
class _Cell:
    text: str
    header: bool
    attributes: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class CashCell:
    amount: AmountInput
    evidence: CashEvidence
    attributes: tuple[tuple[str, str | None], ...]
    header: str | None = field(default=None, kw_only=True)


class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[_Cell]]] = []
        self.table: list[list[_Cell]] | None = None
        self.row: list[_Cell] | None = None
        self.parts: list[str] | None = None
        self.cell_tag = ""
        self.cell_attributes: tuple[tuple[str, str | None], ...] = ()
        self.outside: list[str] = []
        self.outside_parts: list[str] = []

    def _finish_block(self, tag: str | None = None) -> None:
        if tag in (None, "p", "title", "table", "br") and self.outside_parts:
            text = "".join(self.outside_parts).strip()
            if text:
                self.outside.append(text)
            self.outside_parts.clear()

    def close(self) -> None:
        super().close()
        self._finish_block()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._finish_block(tag)
        if tag in ("script", "style"):
            raise ValueError("실행 코드·스타일이 포함된 구간은 지원하지 않습니다")
        if tag == "table":
            if self.table is not None or len(self.tables) >= 2:
                raise ValueError("중첩 표나 두 개를 넘는 표는 지원하지 않습니다")
            self.table = []
            self.tables.append(self.table)
        elif tag == "tr":
            if self.table is None or self.row is not None:
                raise ValueError("행의 경계가 불명확합니다")
            self.row = []
        elif tag in _CELL_TAGS:
            if self.row is None or self.parts is not None:
                raise ValueError("셀의 경계가 불명확합니다")
            if any(k in ("rowspan", "colspan") and v != "1" for k, v in attrs):
                raise ValueError("병합 셀은 지원하지 않습니다")
            self.parts, self.cell_tag = [], tag
            self.cell_attributes = tuple(attrs)

    def handle_endtag(self, tag: str) -> None:
        self._finish_block(tag)
        if tag in _CELL_TAGS:
            if self.parts is None or self.row is None or tag != self.cell_tag:
                raise ValueError("셀의 끝이 불명확합니다")
            self.row.append(_Cell("".join(self.parts).strip(), tag == "th", self.cell_attributes))
            self.parts = None
        elif tag == "tr":
            if self.row is None or self.table is None or self.parts is not None:
                raise ValueError("행의 끝이 불명확합니다")
            self.table.append(self.row)
            self.row = None
        elif tag == "table":
            if self.table is None or self.row is not None:
                raise ValueError("표의 끝이 불명확합니다")
            self.table = None

    def handle_data(self, data: str) -> None:
        if self.parts is not None:
            self.parts.append(data)
        elif self.table is None:
            self.outside_parts.append(data)


def _compact(text: str) -> str:
    return "".join(text.split())


class BalanceConflict(ValueError):
    """Explicitly contradictory source facts cannot be resolved by another reader."""


def check_statement_title(text: str, basis: CashBasis, statement: str) -> None:
    title = re.sub(r"^[0-9.\-]+", "", _compact(text))
    opposite = statement if basis == "consolidated" else f"연결{statement}"
    if title == opposite:
        raise BalanceConflict("선정한 재무 범위와 표 제목이 다릅니다")


def _require_statement_title(
    context: Sequence[Sequence[_Cell]], outside: Sequence[str], basis: CashBasis, statement: str
) -> None:
    for text in chain(outside, (cell.text for row in context for cell in row)):
        check_statement_title(text, basis, statement)
    expected = f"연결{statement}" if basis == "consolidated" else statement
    if not context or len(context[0]) != 1 or _compact(context[0][0].text) != expected:
        if statement == "현금흐름표":
            raise ValueError("현금흐름표의 재무 범위를 확인할 수 없습니다")
        raise ValueError("선정한 재무 범위와 표 제목이 다릅니다")


def declared_unit(text: str) -> str | None:
    match = re.fullmatch(r"\(단위[:：]([^()]+)\)", _compact(text))
    return match[1] if match else None


def conflicting_unit(texts: Iterable[str], unit: str) -> bool:
    """A competing unit can invalidate a table without qualifying as its unit declaration."""
    return any(stated != unit for text in texts for stated in _UNIT_MENTION.findall(_compact(text)))


def _statement_unit(
    context: Sequence[Sequence[_Cell]], rows: Sequence[Sequence[_Cell]], outside: Sequence[str]
) -> str | None:
    # External text may contradict the table but cannot supply a missing declaration.
    units = [unit for row in context for cell in row if (unit := declared_unit(cell.text))]
    cells = (cell.text for row in chain(context, rows) for cell in row)
    if units and conflicting_unit(chain(outside, cells), units[0]):
        raise BalanceConflict("표에 서로 다른 단위가 표시되어 있습니다")
    return units[0] if len(units) == 1 else None


def is_krw_unit(unit: str) -> bool:
    return isinstance(normalize_krw_amount(AmountInput("1", unit)), NormalizedAmount)


def check_period_order(periods: Iterable[tuple[str, date]]) -> None:
    # Columns can be reordered, and a term may have several interim dates.
    terms = sorted(
        (int(match[1]), period)
        for label, period in periods
        if (match := re.match(r"제([0-9]+)기", label))
    )
    if any(earlier[1] > later[1] for earlier, later in pairwise(terms)):
        raise BalanceConflict("기수 순서와 기준일 순서가 다릅니다")


def check_cash_attributes(
    attributes: tuple[tuple[str, str | None], ...], source: AmountInput, basis: CashBasis
) -> None:
    """Reject explicit conflicts without requiring XBRL tags on ordinary HTML cells."""
    fields = dict(attributes)
    if len(fields) != len(attributes):
        raise ValueError("현금 칸의 속성이 중복됩니다")
    if "adecimal" in fields:
        # XBRL decimals refer to KRW precision. For example, 1.234 천원 is precise to 1 원.
        normalized = normalize_krw_amount(source)
        if isinstance(normalized, NormalizedAmount):
            exponent = normalized.amount_krw.as_tuple().exponent
            assert isinstance(exponent, int)  # Normalized financial amounts are finite.
            if fields["adecimal"] != str(-exponent):
                raise BalanceConflict("현금 칸의 정밀도와 표에 표시된 금액·단위가 다릅니다")
    context = fields.get("acontext") or ""
    opposite = "SeparateMember" if basis == "consolidated" else "ConsolidatedMember"
    if context.endswith(f"ifrs-full_{opposite}"):
        raise BalanceConflict("현금 칸의 재무 범위와 표 제목이 다릅니다")


def _read_section(html: str) -> tuple[list[list[_Cell]], list[list[_Cell]], tuple[str, ...]]:
    if len(html.encode("utf-8")) > 256 * 1024:
        raise ValueError("지원하는 구간 크기를 넘었습니다")
    parser = _Tables()
    parser.feed(html)
    parser.close()
    if parser.table is not None or len(parser.tables) != 2:
        raise ValueError("완전한 기간·단위 표와 금액 표가 필요합니다")
    return parser.tables[0], parser.tables[1], tuple(parser.outside)


def _periods_and_unit(
    context: Sequence[Sequence[_Cell]], rows: Sequence[Sequence[_Cell]], outside: Sequence[str]
) -> tuple[dict[str, date], str]:
    periods: dict[str, date] = {}
    for row in context:
        for cell in row:
            text = _compact(cell.text)
            match = re.fullmatch(
                r"(제[0-9]+기(?:(?:[1-3]분기|반기)?말)?)([0-9]{4})\.([0-9]{2})\.([0-9]{2})현재",
                text,
            )
            if match:
                period = date(int(match[2]), int(match[3]), int(match[4]))
                if match[1] in periods:
                    if periods[match[1]] != period:
                        raise BalanceConflict("기간 이름이 중복되며 기준일이 다릅니다")
                    raise ValueError("기간 이름이 중복됩니다")
                periods[match[1]] = period
    unit = _statement_unit(context, rows, outside)
    if not periods or unit is None:
        raise ValueError("명시한 기간과 단일 적용 단위를 확인할 수 없습니다")
    check_period_order(periods.items())
    return periods, unit


type _Rows = tuple[tuple[_Cell, ...], ...]


@dataclass(frozen=True)
class BalanceTable:
    """One section's immutable cells and context, shared across its dated columns."""

    text: str

    @cached_property
    def cells(self) -> tuple[_Rows, _Rows, tuple[str, ...]]:
        context, rows, outside = _read_section(self.text)
        return tuple(map(tuple, context)), tuple(map(tuple, rows)), outside

    @cached_property
    def period_context(self) -> tuple[Mapping[str, date], str]:
        periods, unit = _periods_and_unit(*self.cells)
        return MappingProxyType(periods), unit


def cash_table_review(
    query: CashQuery,
    reason: ReviewReason,
    checked_at: datetime,
    evidence: CashEvidence,
    detail: str,
    *,
    table_issue: CashTableIssue | None = None,
) -> CashNeedsReview:
    return CashNeedsReview(
        query,
        reason,
        checked_at,
        evidence.locator,
        detail,
        "원문 범위·기간·단위와 표 구조를 확인합니다",
        evidence,
        table_issue=table_issue,
    )


def read_cash_cell(
    query: CashQuery,
    html_section: str | BalanceTable,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
) -> CashCell | CashNeedsReview:
    """Bind the raw cell to its requested date, scope, and displayed unit."""

    def review(reason: ReviewReason, detail: str) -> CashNeedsReview:
        return cash_table_review(query, reason, checked_at, evidence, detail)

    if not isinstance(checked_at, datetime) or checked_at.utcoffset() is None:
        raise ValueError("timezone-aware check time required")
    allowed = bases_for_scope(query.scope)
    if basis not in allowed:
        return review("basis_unavailable", "선정 구간의 재무 범위가 요청과 다릅니다")
    try:
        table = BalanceTable(html_section) if isinstance(html_section, str) else html_section
        context, rows, outside = table.cells
        _require_statement_title(context, outside, basis, "재무상태표")
        periods, unit = table.period_context
        labels = [label for label, period in periods.items() if period == query.as_of]
        if not labels:
            return review("period_unavailable", "명시된 기간에 요청한 기준일이 없습니다")
        if len(labels) != 1 or not rows or not all(cell.header for cell in rows[0]):
            raise ValueError("기간이나 머리글이 모호합니다")
        if any(cell.header for row in rows[1:] for cell in row):
            raise ValueError("여러 머리글 구간은 지원하지 않습니다")
        header = [_compact(cell.text) for cell in rows[0]]
        if len(header) < 2 or header[0] or len(set(header)) != len(header):
            raise ValueError("머리글 구조가 모호하거나 중복됩니다")
        if any(label not in periods for label in header[1:]) or labels[0] not in header:
            raise ValueError("기간과 머리글 열을 대응할 수 없습니다")
        column = header.index(labels[0])
        targets = [
            (i, row)
            for i, row in enumerate(rows, 1)
            if row and core_account_name(row[0].text) == _CASH_ACCOUNT
        ]
        if len(targets) != 1:
            return cash_table_review(
                query,
                "extraction_failed",
                checked_at,
                evidence,
                "현금 행이 없거나 중복됩니다",
                table_issue=CashTableIssue.ACCOUNT,
            )
        row_number, row = targets[0]
        if len(row) != len(header) or any(cell.header for cell in row):
            raise ValueError("현금 행과 머리글의 열 구조가 다릅니다")
        source = AmountInput(row[column].text, unit)
        check_cash_attributes(row[column].attributes, source, basis)
        result_evidence = replace(
            evidence,
            locator=f"{evidence.locator} / table[2]/tr[{row_number}]/td[{column + 1}]",
            context="\n".join(cell.text for line in context for cell in line)
            + f"\n입력 범위: {basis}; 선택 열: {rows[0][column].text}",
        )
        return CashCell(source, result_evidence, row[column].attributes, header=header[column])
    except BalanceConflict as error:
        return cash_table_review(
            query,
            "extraction_failed",
            checked_at,
            evidence,
            str(error),
            table_issue=CashTableIssue.CONFLICT,
        )
    except ValueError as error:
        return review("extraction_failed", str(error))


def normalize_cash_cell(
    query: CashQuery,
    basis: CashBasis,
    cell: CashCell,
    evidence: CashEvidence,
    checked_at: datetime,
) -> CashResult:
    normalized = normalize_krw_amount(cell.amount)
    if not isinstance(normalized, NormalizedAmount):
        return cash_table_review(
            query,
            "extraction_failed",
            checked_at,
            evidence,
            "현금 금액이나 적용 단위를 해석할 수 없습니다",
            table_issue=CashTableIssue.AMOUNT_UNIT,
        )
    return CashValue(
        query,
        basis,
        query.as_of,
        cell.amount,
        normalized.amount_krw,
        cell.evidence,
        cell_attributes=cell.attributes,
        cell_header=cell.header,
    )


def extract_cash_table(
    query: CashQuery,
    html_section: str,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
) -> CashResult:
    """Extract a KRW cash value within a caller-selected section."""
    cell = read_cash_cell(query, html_section, basis, evidence, checked_at)
    if isinstance(cell, CashNeedsReview):
        return cell
    return normalize_cash_cell(query, basis, cell, evidence, checked_at)


def cash_table_dates(html_section: str | BalanceTable) -> tuple[date, ...]:
    """Discover explicit period labels only; callers must validate each cash column."""
    table = BalanceTable(html_section) if isinstance(html_section, str) else html_section
    periods, _ = table.period_context
    return tuple(periods.values())


def balance_cash_absent(html_section: str, basis: CashBasis) -> bool:
    """Distinguish a fully readable sheet without the account from a failed cell lookup."""
    try:
        context, rows, outside = _read_section(html_section)
        _require_statement_title(context, outside, basis, "재무상태표")
        periods, unit = _periods_and_unit(context, rows, outside)
    except ValueError:
        return False
    if not is_krw_unit(unit) or len(rows) < 2 or not all(cell.header for cell in rows[0]):
        return False
    header = [_compact(cell.text) for cell in rows[0]]
    if (
        len(header) < 2
        or header[0]
        or len(set(header)) != len(header)
        or set(header[1:]) != periods.keys()
        or len(set(periods.values())) != len(periods)
    ):
        return False
    for row in rows[1:]:
        if (
            len(row) != len(header)
            or not row[0].text
            or any(cell.header for cell in row)
            or _CASH_ACCOUNT in _compact(row[0].text)
            or any(("acode", "ifrs-full_CashAndCashEquivalents") in c.attributes for c in row)
        ):
            return False
    return True
