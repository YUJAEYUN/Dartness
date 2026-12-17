"""Check a previously reviewed row, without assigning identities from similar names."""

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import unquote

from dartness.disclosures.viewer import viewer_parameters
from dartness.finance.amounts import AmountInput, NormalizedAmount, normalize_krw_amount


@dataclass(frozen=True)
class Filing:
    receipt: str
    filer_code: str
    filed_on: date
    title: str
    xml_sha256: str


@dataclass(frozen=True)
class IssueRow:
    """The caller resolves issue identity, names and role boundaries from source evidence."""

    issue_id: str
    issuer_code: str
    issuer_name: str
    filing: Filing
    line: int
    section: str
    url: str
    cells: tuple[str, ...]
    unit: str
    managers: tuple[str, ...]
    issuer_aliases: tuple[str, ...] = ()
    as_of: date | None = None


@dataclass(frozen=True)
class Terms:
    issued_on: date
    maturity_on: date
    amount_krw: int
    managers: tuple[str, ...]


def _check_evidence(row: IssueRow) -> None:
    filing = row.filing
    if not re.fullmatch(r"[0-9a-f]{64}", filing.xml_sha256):
        raise ValueError("invalid_xml_hash")
    if type(row.line) is not int or row.line < 1 or not row.section.strip():
        raise ValueError("missing_source_location")
    base, _, fragment = row.url.partition("#:~:text=")
    params = viewer_parameters(base)
    if "eleId" not in params or params["rcpNo"] != [filing.receipt]:
        raise ValueError("wrong_filing_link")
    anchor = unquote(fragment, errors="strict")
    if not anchor.strip() or not any(anchor in cell for cell in row.cells):
        raise ValueError("missing_row_text")


def _name(text: str) -> str:
    return re.sub(r"\s+|㈜|\(주\)", "", text)


def _manager(text: str) -> str:
    return _name(text).replace("케이비증권", "KB증권")


def _check_parties(row: IssueRow) -> tuple[str, ...]:
    if row.issuer_code != row.filing.filer_code or not re.fullmatch(r"[0-9]{8}", row.issuer_code):
        raise ValueError("direct_issuer_required")
    labels = {_name(label) for label in (row.issuer_name, *row.issuer_aliases)}
    if "" in labels or _name(row.cells[0]) not in labels:
        raise ValueError("issuer_label_mismatch")
    managers = tuple(_manager(name) for name in row.managers)
    if not managers or len(set(managers)) != len(managers):
        raise ValueError("missing_or_duplicate_manager")
    if any(name in ("", "-", "해당사항없음") or "," in name for name in managers):
        raise ValueError("invalid_manager_label")
    # Some original cells have no separators. Keep the reviewed segmentation and order.
    compact = _manager(row.cells[9])
    if compact not in (",".join(managers), "".join(managers)):
        raise ValueError("manager_cell_mismatch")
    return managers


def _day(text: str) -> date:
    match = re.fullmatch(r"([0-9]{4})년 ([0-9]{2})월 ([0-9]{2})일", text)
    if not match:
        match = re.fullmatch(r"([0-9]{4})\.([0-9]{2})\.([0-9]{2})", text)
    if not match:
        raise ValueError("unsupported_debt_date")
    return date(*(int(value) for value in match.groups()))


def _amount(raw: str, unit: str) -> int:
    result = normalize_krw_amount(AmountInput(raw, unit))
    if not isinstance(result, NormalizedAmount):
        raise ValueError(result.reason)
    amount = result.amount_krw
    if not 0 < amount <= 2**63 - 1 or amount != amount.to_integral_value():
        raise ValueError("positive_whole_krw_required")
    return int(amount)


def check_row(row: IssueRow) -> Terms:
    if len(row.cells) != 10 or not row.issue_id.strip():
        raise ValueError("issue_and_ten_source_cells_required")
    _check_evidence(row)
    managers = _check_parties(row)
    issued, maturity = _day(row.cells[3]), _day(row.cells[7])
    cutoff = row.as_of or row.filing.filed_on
    if maturity <= issued or not issued <= cutoff <= row.filing.filed_on:
        raise ValueError("inconsistent_issue_dates")
    return Terms(issued, maturity, _amount(row.cells[4], row.unit), managers)
