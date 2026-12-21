"""Cross-check an independently verified balance against an untagged annual cash flow."""

import re
from datetime import date
from decimal import Decimal
from itertools import groupby

from dartness.cash.extraction.own_statement import (
    _compact,
    _period_columns,
    _require_plain_amount_cell,
    _verify_header,
)
from dartness.cash.extraction.source_cells import SourceNode, source_nodes
from dartness.cash.extraction.table import conflicting_unit, declared_unit, is_krw_unit
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.own_balance import own_issuer_and_unit, own_statement_tables, same_issuer
from dartness.finance.account_label import core_account_name
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount

_TERM = r"제([0-9]+)(?:\((당|전|전전)\))?기"
_DAY = r"([0-9]{4}년[0-9]{1,2}월[0-9]{1,2}일|[0-9]{4}\.[0-9]{2}\.[0-9]{2})"
_SPAN = re.compile(rf"{_TERM}:?{_DAY}부터{_DAY}까지")
_TITLE = re.compile(r"(?:[다라]\.)?현금흐름표")
_MARKERS = ("당", "전", "전전")
_ACCOUNT = re.compile(r"(?:당)?기말(?:의)?현금(?:및현금성자산)?")


def _flow_tables(text: str) -> tuple[str, str, int]:
    issuer, tables = own_statement_tables(text)
    candidates: list[int] = []
    for index, (start, _, heading) in enumerate(tables):
        gap = text[tables[index - 1][1] : start] if index else ""
        captions = re.findall(r"<P\b[^>]*>([^<>]*)</P>", gap)
        titles = [_compact(s) for s in captions if "현금흐름표" in _compact(s)]
        if heading and "현금흐름표" in heading:
            titles.append(heading)
        if titles:
            if (
                len(titles) != 1
                or not _TITLE.fullmatch(titles[0])
                or re.search(r"연결|요약|단위[:：]|회사명[:：]|<!--|<script", _compact(gap), re.I)
            ):
                raise ValueError("ambiguous_own_flow_title")
            candidates.append(index)
    if len(candidates) != 1:
        raise ValueError("missing_or_duplicate_own_flow")
    first = candidates[0]
    last = next(
        (
            i
            for i in range(first + 1, min(first + 4, len(tables)))
            if tables[i][2] in ("과목", "계정과목", "구분")
        ),
        None,
    )
    if last is None:
        raise ValueError("missing_own_flow_table")
    start = tables[first][0]
    return issuer, text[start : tables[last][1]], start


def _day(value: str) -> date:
    year, month, day = re.findall("[0-9]+", value)
    return date(int(year), int(month), int(day))


def _periods(
    context: list[list[SourceNode]], serial: int, start: date, end: date
) -> dict[int, tuple[date, str | None]]:
    dates: dict[int, tuple[date, str | None]] = {}
    for row in context:
        if len(row) == 1 and not row[0].text.strip():
            continue
        index = len(dates)
        match = _SPAN.fullmatch(_compact(row[0].text))
        if len(row) != 1 or not match or index >= len(_MARKERS):
            raise ValueError("invalid_own_flow_period")
        term, marker, since, until = match.groups()
        first, last = _day(since), _day(until)
        if (
            int(term) != serial - index
            or marker not in (None, _MARKERS[index])
            or first > last
            or (index == 0 and (first, last) != (start, end))
            or (index > 0 and last >= start)
        ):
            raise ValueError("own_flow_period_mismatch")
        dates[int(term)] = last, _MARKERS[index]
        start = first
    if not dates:
        raise ValueError("missing_own_flow_period")
    return dates


def _closing(label: str) -> bool:
    # The shorter label is comparison evidence only. It cannot supply a standalone value.
    account = core_account_name(re.sub(r"^[IVXⅠ-Ⅻ]+\.", "", _compact(label)))
    return _ACCOUNT.fullmatch(account) is not None


def _amount_cell(section: str, rows: list[list[SourceNode]], column: SourceNode) -> SourceNode:
    matches = [row for row in rows[1:] if _closing(row[0].text)]
    if len(matches) != 1 or column.column is None:
        raise ValueError("missing_or_duplicate_own_flow_closing")
    row = matches[0]
    if len(row) != sum(cell.colspan for cell in rows[0]) or any(
        cell.rowspan != 1 or cell.colspan != 1 or cell.column != n for n, cell in enumerate(row)
    ):
        raise ValueError("invalid_own_flow_row")
    group = row[column.column : column.column + column.colspan]
    values = [node for node in group if node.text.strip()]
    if len(values) != 1:
        raise ValueError("ambiguous_own_flow_value")
    _require_plain_amount_cell(section, values[0])
    return values[0]


def _read_closing(
    issuer: str, section: str, serial: int, start: date, end: date
) -> tuple[SourceNode, str]:
    nodes = source_nodes(section)
    table = nodes[-1].table
    if table is None or any(n.row is None for n in nodes):
        raise ValueError("unexpected_own_flow_text")
    groups = [list(g) for _, g in groupby(nodes, key=lambda n: (n.table, n.row))]
    context = [g for g in groups if g[0].table != table]
    rows = [g for g in groups if g[0].table == table]
    if len(context) < 2 or any(n.rowspan != 1 for row in context for n in row):
        raise ValueError("incomplete_own_flow_context")
    if len(context[0]) == 1 and _TITLE.fullmatch(_compact(context[0][0].text)):
        context.pop(0)
    if len(context) < 2 or len({sum(n.colspan for n in row) for row in context}) != 1:
        raise ValueError("incomplete_own_flow_context")
    name, declaration = own_issuer_and_unit([n.text for n in context.pop()])
    if not same_issuer(issuer, name):
        raise ValueError("own_flow_issuer_mismatch")
    unit = declared_unit(declaration)
    if not unit or not is_krw_unit(unit) or conflicting_unit((n.text for n in nodes), unit):
        raise ValueError("invalid_own_flow_unit")
    periods = _periods(context, serial, start, end)
    _verify_header(section, rows)
    column = _period_columns(rows[0], periods)[end]
    return _amount_cell(section, rows, column), unit


def verify_own_flow(
    document: bytes, *, corp_code: str, start: date, end: date, amount: Decimal
) -> dict[str, object]:
    """Compare only after the caller verifies a balance in the same legal-entity report."""
    if (
        not isinstance(document, bytes)
        or not isinstance(corp_code, str)
        or not re.fullmatch("[0-9]{8}", corp_code)
        or not isinstance(amount, Decimal)
        or not amount.is_finite()
        or amount < 0
    ):
        raise ValueError("invalid_own_flow_input")
    meta = read_native_metadata(document, periodic=True, expected_company=corp_code)
    serials = re.findall(
        r'<(P|SPAN)(?:USERMARK="[^"]*")?>\(제([0-9]+)기\)</\1>', _compact(meta.cover.text)
    )
    if (
        meta.report_code != "11011"
        or (start, end) != (meta.period_start, meta.period_end)
        or len(serials) != 1
        or "<!--" in meta.cover.text
    ):
        raise ValueError("own_flow_cover_mismatch")
    text = document.decode("utf-8")
    issuer, section, offset = _flow_tables(text)
    cell, unit = _read_closing(issuer, section, int(serials[0][1]), start, end)
    result = normalize_krw_amount(AmountInput(cell.text, unit))
    if not isinstance(result, NormalizedAmount) or result.amount_krw != amount:
        raise ValueError("own_flow_amount_mismatch")
    line = text.count("\n", 0, offset + cell.start) + 1
    return {
        "amount_krw": format(result.amount_krw, "f"),
        "locator": f"III. 재무에 관한 사항 / 4. 재무제표 / 현금흐름표 / line {line} / "
        f"chars[{offset + cell.start}:{offset + cell.end}]",
        "raw_amount": cell.text,
        "unit": unit,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
    }
