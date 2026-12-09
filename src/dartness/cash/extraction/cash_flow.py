"""Read the explicitly dated closing cash row in a tagged cash flow statement."""

import re
from calendar import monthrange
from dataclasses import replace
from datetime import date, datetime

from dartness.account_label import core_account_name
from dartness.amounts import AmountInput
from dartness.cash.contract import CashBasis, CashEvidence, CashQuery, CashResult, CashValue
from dartness.cash.extraction.table import (
    CashCell,
    _Cell,
    _compact,
    _read_section,
    cash_table_review,
    normalize_cash_cell,
)

_PERIOD = re.compile(
    r"(제[0-9]+기(?:(?:[1-3]분기|반기)?말|[1-3]분기|반기)?)"
    r"([0-9]{4}\.[0-9]{2}\.[0-9]{2})부터([0-9]{4}\.[0-9]{2}\.[0-9]{2})까지"
)
_CLOSING = re.compile(r"(?:기말|당기말|분기말|반기말)(?:의)?현금및현금성자산")
_ROMAN_OUTLINE = re.compile(r"^[IVXLCDM]+\s*\.\s*")
_DECIMALS = {"원": "0", "천원": "-3", "백만원": "-6", "억원": "-8"}
_CONTEXT_PERIODS = {3: "FQA", 6: "HYA", 9: "TQA", 12: "FY"}


def _current_column(
    context: list[list[_Cell]], rows: list[list[_Cell]], basis: CashBasis
) -> tuple[int, date, date, str]:
    title = "연결현금흐름표" if basis == "consolidated" else "현금흐름표"
    if not context or len(context[0]) != 1 or _compact(context[0][0].text) != title:
        raise ValueError("현금흐름표의 재무 범위를 확인할 수 없습니다")
    periods: dict[str, tuple[date, date]] = {}
    units: list[str] = []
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
            unit = re.fullmatch(r"\(단위:([^()]+)\)", text)
            if unit:
                units.append(unit[1])
    if len(units) != 1 or units[0] not in _DECIMALS:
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
    return 1, start, end, units[0]


def cash_flow_period(html_section: str, basis: CashBasis) -> tuple[date, date]:
    context, rows = _read_section(html_section)
    _, start, end, _ = _current_column(context, rows, basis)
    return start, end


def _check_native_cell(cell: _Cell, start: date, end: date, basis: CashBasis, unit: str) -> None:
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    period = _CONTEXT_PERIODS.get(months)
    attrs = dict(cell.attributes)
    member = "ConsolidatedMember" if basis == "consolidated" else "SeparateMember"
    scope = f"ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_{member}"
    if (
        period is None
        or start.day != 1
        or end.day != monthrange(end.year, end.month)[1]
        or len(attrs) != len(cell.attributes)
        or attrs.get("acode") != "ifrs-full_CashAndCashEquivalents"
        or attrs.get("anegated") != "N"
        or attrs.get("adecimal") != _DECIMALS[unit]
        or attrs.get("acontext") != f"CFY{end.year}e{period}_{scope}"
    ):
        raise ValueError("현금흐름표 기말 셀의 계정·단위·기간·범위가 원문 표기와 일치하지 않습니다")


def read_cash_flow_cash(
    query: CashQuery,
    html_section: str,
    basis: CashBasis,
    evidence: CashEvidence,
    checked_at: datetime,
    *,
    rendered: bool = False,
) -> CashResult:
    try:
        context, rows = _read_section(html_section)
        column, start, end, unit = _current_column(context, rows, basis)
        if end != query.as_of:
            return cash_table_review(
                query,
                "period_unavailable",
                checked_at,
                evidence,
                "현금흐름표의 당기말과 요청 기준일이 다릅니다",
            )
        targets = [
            (index, row)
            for index, row in enumerate(rows[1:], 2)
            if row and _CLOSING.fullmatch(core_account_name(_ROMAN_OUTLINE.sub("", row[0].text)))
        ]
        if len(targets) != 1:
            raise ValueError("현금흐름표 기말 현금및현금성자산 행이 없거나 중복됩니다")
        index, row = targets[0]
        if len(row) != len(rows[0]) or any(cell.header for cell in row):
            raise ValueError("현금흐름표 기말 현금 행의 열 구조가 머리글과 다릅니다")
        cell = row[column]
        if not rendered:
            _check_native_cell(cell, start, end, basis, unit)
        located = replace(
            evidence,
            locator=f"{evidence.locator} / table[2]/tr[{index}]/td[{column + 1}]",
            context=(
                f"{context[0][0].text} / {row[0].text} / {start}~{end} / 단위 {unit} / 범위 {basis}"
            ),
        )
        raw = CashCell(AmountInput(cell.text, unit), located, cell.attributes)
        result = normalize_cash_cell(query, basis, raw, evidence, checked_at)
        if isinstance(result, CashValue):
            return replace(result, source_statement="cash_flow")
        return result
    except ValueError as error:
        return cash_table_review(query, "extraction_failed", checked_at, evidence, str(error))
