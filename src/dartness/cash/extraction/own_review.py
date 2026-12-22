"""Bound and re-verify an agent-located balance in an untagged own statement.

The agent only points at cells. Every accepted value must satisfy the rules in this module and
agree with the closing balance of the cash flow statement in the same section
(docs/specs/cash-cell-review.md#own-statement).
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from xml.etree import ElementTree

from dartness.cash.contract import CashBasis, CashEvidence, CashQuery, CashValue
from dartness.cash.extraction.source_cells import SourceNode, source_nodes
from dartness.cash.extraction.table import conflicting_unit, is_krw_unit
from dartness.disclosures.own_balance import own_section_tables, same_issuer
from dartness.disclosures.types import ReportSection
from dartness.finance.account_label import core_account_name
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount

OWN_REVIEW_LOCATOR = "III. 재무에 관한 사항 / 4. 재무제표 / 재무상태표"
_FLOW_LOCATOR = "III. 재무에 관한 사항 / 4. 재무제표 / 현금흐름표"
_MAX_BYTES = 256 * 1024
_CASH = "현금및현금성자산"
_NUMBERED = re.compile(r"^[0-9]+\)")
_TERM = re.compile(r"제([0-9]+)(?:\((당|전|전전)\))?기(?:\((당|전|전전)\))?")
_DAY = re.compile(r"([0-9]{4})(?:년|\.|-|/)([0-9]{1,2})(?:월|\.|-|/)([0-9]{1,2})(?![0-9])")
_YEAR = re.compile(r"(?<![0-9])(20[0-9]{2})(?:년|연도|\(|\)|$|(?=제))")
_RELATIVE = re.compile(r"(당|전전|전)기")
_DATE = r"[0-9]{4}(?:년|\.|-|/)[0-9]{1,2}(?:월|\.|-|/)[0-9]{1,2}(?:일|\.)?"
# A declaration contains only the term, its date or date range, and notes in parentheses.
_DECLARATION = re.compile(
    rf"(?:기?말|기초|초|반기말|분기말|반기|분기)?[:(]?(?:{_DATE}(?:부터|~|-))?{_DATE}"
    r"(?:현재|까지)?(?:\([^()]*\)|[^가-힣0-9])*"
)
_UNIT = re.compile(r"\(단위[:：]([^()]+)\)")
_OTHER_STATEMENT = re.compile(r"연결|요약|손익계산서|현금흐름표|자본변동표|이익잉여금처분")
_FLOW_TITLE = re.compile(r"(?:[가-하]\.|[0-9]+[.)])?(?:반기|분기)?현금흐름표(?=$|[(제])")
_FLOW_COMPETITOR = re.compile(r"연결|요약|손익계산서|재무상태표|자본변동표|이익잉여금처분")
_CLOSING = re.compile(r"(?:당)?(?:반기|분기|기)말(?:의)?현금(?:및현금성자산)?")
_CLOSING_PREFIX = re.compile(r"^[IVXⅠ-Ⅻ]+\.")
_CLOSING_FORMULA = re.compile(r"\([ⅠⅡⅢⅣⅤⅥⅦⅧIVX+±-]+\)$")
_CELL_STYLE = {"align", "valign", "width", "height", "rowspan", "colspan"}
_FONT_STYLE = re.compile(r"(?:(?:F-[A-Z]*[0-9]+|B|I)\s*)*")


@dataclass(frozen=True)
class OwnReviewArea:
    issuer: str
    balance: ReportSection
    flow: str | None
    flow_line: int


def _compact(text: str) -> str:
    return "".join(text.split())


def _is_cash(text: str) -> bool:
    return core_account_name(_NUMBERED.sub("", _compact(text), count=1)) == _CASH


def _closing(text: str) -> bool:
    label = _CLOSING_FORMULA.sub("", _CLOSING_PREFIX.sub("", _compact(text)))
    return _CLOSING.fullmatch(core_account_name(label)) is not None


def _cells(nodes: tuple[SourceNode, ...]) -> list[SourceNode]:
    return [node for node in nodes if node.row is not None and node.column is not None]


def _has_cash_row(text: str) -> bool:
    return any(node.column == 0 and _is_cash(node.text) for node in _cells(source_nodes(text)))


def _flow_area(
    text: str, tables: list[tuple[int, int, str | None]], opening: int
) -> tuple[str | None, int]:
    """Bound the cash flow table after the balance; a nearby title must name that statement."""
    boundaries = [opening, *(end for _, end, _ in tables)]
    for index, (start, end, _) in enumerate(tables):
        nodes = _cells(source_nodes(text[start:end]))
        if not any(node.column == 0 and _closing(node.text) for node in nodes):
            continue
        # The title, context and amounts can occupy up to three adjacent tables.
        for first in range(index, max(index - 3, -1), -1):
            area = text[boundaries[first] : end]
            heads = [
                _compact(n.text) for n in source_nodes(area) if n.start < start - boundaries[first]
            ]
            if any(_FLOW_COMPETITOR.search(head) for head in heads):
                break
            if any(_FLOW_TITLE.match(head) for head in heads):
                return area, text.count("\n", 0, boundaries[first]) + 1
        return None, 0
    return None, 0


def find_own_review_area(document: bytes) -> OwnReviewArea | None:
    """Return the own-statement area up to its first cash table, or None if it is not bounded.

    The caller has already verified the company, report kind and absence of a tagged group.
    """
    try:
        text = document.decode("utf-8")
        issuer, start, tables = own_section_tables(text)
        index = next(
            (i for i, (a, b, _) in enumerate(tables) if _has_cash_row(text[a:b])), len(tables)
        )
        if index == len(tables):
            return None
        section = text[start : tables[index][1]]
        if len(section.encode()) > _MAX_BYTES:
            return None
        source_nodes(section)
        flow, flow_line = _flow_area(text, tables[index + 1 :], tables[index][1])
    except ValueError:
        return None
    line = text.count("\n", 0, start) + 1
    return OwnReviewArea(
        issuer,
        ReportSection(
            section,
            f"{OWN_REVIEW_LOCATOR} / line {line}",
            hashlib.sha256(section.encode()).hexdigest(),
            "own_statement",
        ),
        flow,
        flow_line,
    )


def _declared_terms(nodes: tuple[SourceNode, ...]) -> dict[int, tuple[date, int]]:
    """Read each term and its closing date from the same node; repeated terms must agree."""
    found: dict[int, tuple[date, int]] = {}
    for node in nodes:
        text = _compact(node.text)
        terms = list(_TERM.finditer(text))
        for index, term in enumerate(terms):
            end = terms[index + 1].start() if index + 1 < len(terms) else len(text)
            segment = text[term.end() : end]
            if _DECLARATION.fullmatch(segment) is None:
                continue
            days = _DAY.findall(segment)
            actual = date(*(int(part) for part in days[-1]))
            serial = int(term[1])
            known = found.get(serial)
            if known is None or known[0] == actual:
                found.setdefault(serial, (actual, node.id))
            else:
                # An opening balance can repeat an earlier term; keep its latest date.
                found[serial] = max(known, (actual, node.id))
    return found


def _current_term(nodes: tuple[SourceNode, ...], as_of: date) -> tuple[int, int]:
    terms = _declared_terms(nodes)
    serials = [serial for serial, (actual, _) in terms.items() if actual == as_of]
    if len(serials) != 1 or serials[0] != max(terms):
        raise ValueError("own_cell_period_not_declared")
    ordered = [terms[serial][0] for serial in sorted(terms)]
    if any(earlier >= later for earlier, later in zip(ordered, ordered[1:], strict=False)):
        raise ValueError("own_cell_period_order")
    return serials[0], terms[serials[0]][1]


def _covers(node: SourceNode, column: int) -> bool:
    return node.column is not None and node.column <= column < node.column + node.colspan


def _headings(cells: list[SourceNode], value: SourceNode) -> list[SourceNode]:
    """Collect the heading cells above the value; account rows cannot describe a column."""
    assert value.row is not None and value.column is not None
    return [
        node
        for node in cells
        if node.table == value.table
        and node.row is not None
        and node.row + node.rowspan <= value.row
        and _covers(node, value.column)
        and any(pattern.search(_compact(node.text)) for pattern in (_TERM, _RELATIVE, _YEAR))
    ]


def _column_matches(headings: list[SourceNode], serial: int, as_of: date) -> bool:
    text = [_compact(node.text) for node in headings]
    terms = [match for item in text for match in _TERM.finditer(item)]
    markers = {match[2] or match[3] for match in terms} - {None}
    markers |= {match[1] for item in text for match in _RELATIVE.finditer(item)}
    years = {int(year) for item in text for year in _YEAR.findall(item)}
    return not (
        not (terms or markers)
        or {int(match[1]) for match in terms} - {serial}
        or markers - {"당"}
        or years - {as_of.year}
        or any("기초" in item for item in text)
    )


def _column_amount(
    cells: list[SourceNode], headings: list[SourceNode], value: SourceNode, unit: str
) -> AmountInput:
    """A merged heading can cover a subtotal column, but only one amount may be present."""
    columns = {
        column
        for node in headings
        if node.column is not None
        for column in range(node.column, node.column + node.colspan)
    }
    amounts = [
        node
        for node in cells
        if node.table == value.table
        and node.row == value.row
        and node.column in columns
        and node.text.strip()
    ]
    if amounts != [value] or value.rowspan != 1 or value.colspan != 1:
        raise ValueError("own_cell_amount_ambiguous")
    return AmountInput(value.text, unit)


def _check_plain_cell(section: str, value: SourceNode) -> None:
    """Accept only layout attributes and plain text; other markup can change the meaning."""
    try:
        cell = ElementTree.fromstring(section[value.start : value.end])
    except ElementTree.ParseError as error:
        raise ValueError("own_cell_markup") from error
    if (
        cell.tag.lower() != "td"
        or len(cell)
        or (cell.text or "").strip() != value.text
        or any(
            name.lower() not in _CELL_STYLE
            and not (name.lower() == "usermark" and _FONT_STYLE.fullmatch(content.strip()))
            for name, content in cell.attrib.items()
        )
    ):
        raise ValueError("own_cell_markup")


def _krw(amount: AmountInput) -> NormalizedAmount:
    normalized = normalize_krw_amount(amount)
    if not isinstance(normalized, NormalizedAmount):
        raise ValueError("own_cell_amount_or_unit")
    return normalized


def _applied_unit(nodes: tuple[SourceNode, ...]) -> tuple[str, list[SourceNode]]:
    declared = [(unit, node) for node in nodes for unit in _UNIT.findall(_compact(node.text))]
    units = {unit for unit, _ in declared}
    if len(units) != 1:
        raise ValueError("own_cell_unit_not_declared")
    unit = units.pop()
    if not is_krw_unit(unit) or conflicting_unit((node.text for node in nodes), unit):
        raise ValueError("own_cell_unit_conflict")
    return unit, [node for _, node in declared]


def _check_issuer(nodes: tuple[SourceNode, ...], unit_nodes: list[SourceNode], name: str) -> None:
    """A company printed beside the unit must be the filing company."""
    for unit in unit_nodes:
        beside = [
            node.text
            for node in nodes
            if unit.row is not None and (node.table, node.row) == (unit.table, unit.row)
        ] or [unit.text]
        for text in beside:
            label = re.sub(r"\(\s*단위\s*[:：][^()]*\)", "", text).strip()
            if label and not _DAY.search(_compact(label)) and not same_issuer(name, label):
                raise ValueError("own_cell_issuer_mismatch")


def _check_flow(
    area: OwnReviewArea, value: CashValue, serial: int, as_of: date
) -> tuple[SourceNode, str]:
    """Re-read the closing balance of the same term without using the agent's selection."""
    if area.flow is None:
        raise ValueError("own_cell_cash_flow_missing")
    nodes = source_nodes(area.flow)
    cells = _cells(nodes)
    unit, unit_nodes = _applied_unit(nodes)
    if unit != value.raw_amount.unit:
        raise ValueError("own_cell_cash_flow_unit")
    _check_issuer(nodes, unit_nodes, area.issuer)
    closing = [node for node in cells if node.column == 0 and _closing(node.text)]
    if len(closing) != 1:
        raise ValueError("own_cell_cash_flow_closing")
    terms = _declared_terms(nodes)
    if terms and terms.get(serial, (None, 0))[0] != as_of:
        raise ValueError("own_cell_cash_flow_period")
    matched = []
    for node in cells:
        if (node.table, node.row) != (closing[0].table, closing[0].row) or node is closing[0]:
            continue
        headings = _headings(cells, node)
        if _column_matches(headings, serial, as_of) and node.text.strip():
            matched.append(node)
    if len(matched) != 1 or matched[0].colspan != 1 or matched[0].rowspan != 1:
        raise ValueError("own_cell_cash_flow_column")
    _check_plain_cell(area.flow, matched[0])
    if _krw(AmountInput(matched[0].text, unit)).amount_krw != value.amount_krw:
        raise ValueError("own_cell_cash_flow_mismatch")
    return matched[0], unit


def verify_own_cells(
    area: OwnReviewArea,
    selected: Mapping[str, int],
    query: CashQuery,
    basis: CashBasis,
    evidence: CashEvidence,
) -> tuple[CashValue, CashValue]:
    """Return the balance and the separately re-read closing balance, or raise."""
    nodes = source_nodes(area.balance.text)
    if basis != "standalone" or query.scope != "standalone":
        raise ValueError("own_cell_scope")
    account, header, value, period, unit_node = (
        nodes[selected[key]] for key in ("account", "header", "value", "period", "unit")
    )
    if (
        value.row is None
        or value.column is None
        or (account.table, account.row, account.column) != (value.table, value.row, 0)
        or value.column < account.colspan
    ):
        raise ValueError("own_cell_row_mismatch")
    cells = _cells(nodes)
    rows = [node for node in cells if node.column == 0 and _is_cash(node.text)]
    if rows != [account]:
        raise ValueError("own_cell_account_not_unique")
    before = nodes[: value.id]
    titles = [_compact(node.text) for node in before]
    if any(_OTHER_STATEMENT.search(title) for title in titles):
        raise ValueError("own_cell_other_statement")
    if not any("재무상태표" in title for title in titles):
        raise ValueError("own_cell_statement_title")
    unit, unit_nodes = _applied_unit(before)
    if unit_node not in unit_nodes:
        raise ValueError("own_cell_unit_reference")
    _check_issuer(before, unit_nodes, area.issuer)
    serial, period_id = _current_term(before, query.as_of)
    if period.id != period_id:
        raise ValueError("own_cell_period_reference")
    headings = _headings(cells, value)
    if header not in headings:
        raise ValueError("own_cell_header_reference")
    if not _column_matches(headings, serial, query.as_of):
        raise ValueError("own_cell_column_period_mismatch")
    amount = _column_amount(cells, headings, value, unit)
    _check_plain_cell(area.balance.text, value)
    located = replace(
        evidence,
        locator=f"{evidence.locator} / "
        + "; ".join(
            f"{key}=node[{number}] chars[{nodes[number].start}:{nodes[number].end}]"
            for key, number in selected.items()
        ),
        context="에이전트가 찾은 칸을 코드가 다시 확인했습니다.\n"
        + "\n".join(f"{key}: {nodes[number].text}" for key, number in selected.items()),
    )
    balance = CashValue(query, basis, query.as_of, amount, _krw(amount).amount_krw, located)
    closing, _ = _check_flow(area, balance, serial, query.as_of)
    flow_evidence = replace(
        evidence,
        locator=f"{_FLOW_LOCATOR} / line {area.flow_line} / "
        f"value=node[{closing.id}] chars[{closing.start}:{closing.end}]",
        context="같은 재무제표 절의 현금흐름표 기말 금액",
    )
    raw = AmountInput(closing.text, unit)
    return balance, CashValue(
        query,
        basis,
        query.as_of,
        raw,
        _krw(raw).amount_krw,
        flow_evidence,
        source_statement="cash_flow",
    )
