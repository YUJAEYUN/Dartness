"""Read the explicitly dated closing cash row in a tagged cash flow statement."""

import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, datetime

from dartness.cash.contract import (
    CashBasis,
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashResult,
    CashTableIssue,
    CashValue,
)
from dartness.cash.extraction.table import (
    BalanceConflict,
    CashCell,
    _Cell,
    _compact,
    _read_section,
    _require_statement_title,
    _statement_unit,
    cash_table_review,
    check_cash_attributes,
    check_period_order,
    is_krw_unit,
    normalize_cash_cell,
)
from dartness.finance.account_label import core_account_name
from dartness.finance.amounts import AmountInput

_PERIOD = re.compile(
    r"(제[0-9]+기(?:(?:[1-3]분기|반기)?말|[1-3]분기|반기)?)"
    r"([0-9]{4}\.[0-9]{2}\.[0-9]{2})부터([0-9]{4}\.[0-9]{2}\.[0-9]{2})까지"
)
_CLOSING = re.compile(r"(?:기말|당기말|분기말|반기말)(?:의)?현금(?:및현금성자산)?")
# Keep the published sums intact. Arbitrary parenthesized text may change the account.
_QUARTERLY_CLOSING = {
    "당분기말현금및현금성자산",
    "당분기말의현금및현금성자산",
    "분기말현금및현금성자산(Ⅳ+Ⅴ+Ⅵ)",
    "분기말현금및현금성자산(Ⅴ+Ⅵ)",
}
_CLOSING_CODE = "dart_CashAndCashEquivalentsAtEndOfPeriodCf"
_BALANCE_CODE = "ifrs-full_CashAndCashEquivalents"
_ROMAN_OUTLINE = re.compile(r"^[IVXLCDM]+\s*\.\s*")
_CONTEXT_PERIODS = {3: "FQA", 6: "HYA", 9: "TQA", 12: "FY"}


def _current_column(
    context: list[list[_Cell]], rows: list[list[_Cell]], outside: tuple[str, ...], basis: CashBasis
) -> tuple[int, date, date, str]:
    _require_statement_title(context, outside, basis, "현금흐름표")
    periods: dict[str, tuple[date, date]] = {}
    for row in context[1:]:
        for cell in row:
            text = _compact(cell.text)
            period = _PERIOD.fullmatch(text)
            if period:
                start, end = (
                    date.fromisoformat(value.replace(".", "-")) for value in (period[2], period[3])
                )
                if start > end or period[1] in periods:
                    raise ValueError("현금흐름표 기간의 순서가 맞지 않거나 이름이 중복됩니다")
                periods[period[1]] = (start, end)
    check_period_order((label, end) for label, (_, end) in periods.items())
    unit = _statement_unit(context, rows, outside)
    if unit is None or not is_krw_unit(unit):
        raise ValueError("현금흐름표의 원화 단위를 확인할 수 없습니다")
    if not rows or not all(cell.header for cell in rows[0]):
        raise ValueError("현금흐름표의 머리글을 확인할 수 없습니다")
    headers = [_compact(cell.text) for cell in rows[0]]
    ends = {end for _, end in periods.values()}
    if (
        len(headers) < 2
        or headers[0]
        or len(set(headers)) != len(headers)
        or set(headers[1:]) != periods.keys()
        or len(ends) != len(periods)
        or periods[headers[1]][1] != max(ends)
    ):
        raise ValueError("현금흐름표의 기간과 당기 머리글을 연결할 수 없습니다")
    start, end = periods[headers[1]]
    return 1, start, end, unit


def cash_flow_period(html_section: str, basis: CashBasis) -> tuple[date, date]:
    _, start, end, _ = _current_column(*_read_section(html_section), basis)
    return start, end


def _cash_context(year: int, period: str, basis: CashBasis) -> str:
    member = "ConsolidatedMember" if basis == "consolidated" else "SeparateMember"
    scope = f"ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_{member}"
    return f"CFY{year}e{period}_{scope}"


def check_native_cash_attributes(
    attributes: tuple[tuple[str, str | None], ...],
    start: date,
    end: date,
    basis: CashBasis,
    *,
    allow_closing_code: bool = False,
) -> None:
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    period = _CONTEXT_PERIODS.get(months)
    allowed = {_BALANCE_CODE}
    if allow_closing_code:
        allowed.add(_CLOSING_CODE)
    attrs = dict(attributes)
    if (
        period is None
        or start.day != 1
        or end.day != monthrange(end.year, end.month)[1]
        or attrs.get("acode") not in allowed
        or attrs.get("anegated") != "N"
        or attrs.get("adecimal") is None
        or attrs.get("acontext") != _cash_context(end.year, period, basis)
    ):
        raise ValueError("현금 잔액 칸의 계정·단위·기간·범위가 원문 표기와 일치하지 않습니다")


def _closing_cell(
    rows: list[list[_Cell]], column: int, *, comparing: bool
) -> tuple[int, list[_Cell], _Cell, str]:
    targets = []
    for index, row in enumerate(rows[1:], 2):
        if row:
            label = core_account_name(_ROMAN_OUTLINE.sub("", row[0].text))
            if _CLOSING.fullmatch(label) or (comparing and label in _QUARTERLY_CLOSING):
                targets.append((index, row, label))
    if len(targets) != 1:
        raise ValueError("현금흐름표 기말 현금및현금성자산 행이 없거나 중복됩니다")
    index, row, label = targets[0]
    if len(row) != len(rows[0]) or any(cell.header for cell in row):
        raise ValueError("현금흐름표 기말 현금 행의 열 구조가 머리글과 다릅니다")
    cell = row[column]
    attrs = dict(cell.attributes)
    if comparing and any(
        other is not cell
        and ("acode", _CLOSING_CODE) in other.attributes
        and ("acontext", attrs.get("acontext")) in other.attributes
        for line in rows[1:]
        for other in line[1:]
    ):
        raise ValueError("같은 당기 문맥에 기말 현금 코드가 있는 다른 금액 칸이 있습니다")
    if label.endswith("현금") and (not comparing or attrs.get("acode") != _CLOSING_CODE):
        raise ValueError("짧은 기말 현금 표기는 당기 기말 잔액 코드가 있는 원문 대조에만 씁니다")
    return index, row, cell, label


@dataclass(frozen=True)
class ClosingCash:
    """Keep the dated header and original cell together until both tables are checked."""

    cell: CashCell
    start: date
    end: date
    label: str

    @property
    def header(self) -> str:
        return self.cell.header or ""

    @property
    def quarterly_label(self) -> bool:
        return self.label in _QUARTERLY_CLOSING

    def matches_fiscal_cells(self, balance: CashValue, period: str) -> bool:
        """The extended forms require both native codes and a single exact context."""
        expected = _cash_context(self.start.year, period, "standalone")
        for attributes, code in (
            (balance.cell_attributes, _BALANCE_CODE),
            (self.cell.attributes, _CLOSING_CODE),
        ):
            fields = dict(attributes)
            if (
                fields.get("acode") != code
                or fields.get("acontext") != expected
                or fields.get("anegated") != "N"
                or fields.get("adecimal") != "0"
            ):
                return False
        return (
            balance.basis != "consolidated"
            and balance.raw_amount.unit == self.cell.amount.unit == "원"
        )

    def normalize(
        self, query: CashQuery, basis: CashBasis, evidence: CashEvidence, checked_at: datetime
    ) -> CashResult:
        result = normalize_cash_cell(query, basis, self.cell, evidence, checked_at)
        if isinstance(result, CashValue):
            return replace(result, source_statement="cash_flow")
        return result


def read_closing_cell(
    query: CashQuery,
    html_section: str,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
    *,
    rendered: bool = False,
    comparison_start: date | None = None,
) -> ClosingCash | CashNeedsReview:
    try:
        context, rows, outside = _read_section(html_section)
        column, start, end, unit = _current_column(context, rows, outside, basis)
        if comparison_start is not None and (start != comparison_start or rendered):
            raise ValueError("두 표를 대조하려면 원문과 표지의 시작일이 같아야 합니다")
        if end != query.as_of:
            return cash_table_review(
                query,
                "period_unavailable",
                checked_at,
                evidence,
                "현금흐름표의 당기말과 요청 기준일이 다릅니다",
            )
        index, row, cell, label = _closing_cell(
            rows, column, comparing=comparison_start is not None
        )
        amount = AmountInput(cell.text, unit)
        check_cash_attributes(cell.attributes, amount, basis)
        if not rendered and comparison_start is None:
            check_native_cash_attributes(cell.attributes, start, end, basis)
        located = replace(
            evidence,
            locator=f"{evidence.locator} / table[2]/tr[{index}]/td[{column + 1}]",
            context=(
                f"{context[0][0].text} / {row[0].text} / {start}~{end} / 단위 {unit} / 범위 {basis}"
            ),
        )
        raw = CashCell(amount, located, cell.attributes, header=_compact(rows[0][column].text))
        return ClosingCash(raw, start, end, label)
    except ValueError as error:
        return cash_table_review(
            query,
            "extraction_failed",
            checked_at,
            evidence,
            str(error),
            table_issue=CashTableIssue.CONFLICT if isinstance(error, BalanceConflict) else None,
        )


def read_cash_flow_cash(
    query: CashQuery,
    html_section: str,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
    *,
    rendered: bool = False,
) -> CashResult:
    closing = read_closing_cell(query, html_section, basis, evidence, checked_at, rendered=rendered)
    if isinstance(closing, CashNeedsReview):
        return closing
    return closing.normalize(query, basis, evidence, checked_at)
