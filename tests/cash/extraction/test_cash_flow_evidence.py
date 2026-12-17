"""Original Daishin filing answers and explicit mutations of that public input."""

import hashlib
import io
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.extraction.candidates import StoredCashReport, read_cash_candidates
from dartness.cash.result import CashReportResult
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosures.candidate import CandidateKey
from dartness.disclosures.types import Disclosure
from tests import FIXTURES

FIXTURE = FIXTURES / "cash/daishin-cash-flow-2026-q3"
ORIGIN = json.loads((FIXTURE / "origin.json").read_text(encoding="utf-8"))
RECEIPT = "20261113001261"
ARCHIVE = (FIXTURE / f"{RECEIPT}.zip").read_bytes()
AS_OF = date(2026, 9, 30)
CHECKED = datetime(2026, 12, 9, 9, tzinfo=UTC)
MINIMUM = Decimal("50000000000")
DISCLOSURE = Disclosure(
    RECEIPT,
    "00110893",
    "대신증권",
    "Y",
    "003540",
    "분기보고서 (2026.09)",
    date(2026, 11, 13),
    "대신증권",
    "",
)


def inspect(archive: bytes = ARCHIVE, actual_date: date = AS_OF) -> CashReportResult:
    return inspect_cash_report(
        DISCLOSURE,
        CashQuery(DISCLOSURE.corp_code, actual_date),
        "standalone",
        MINIMUM,
        archive,
        CHECKED,
        report_code="11013",
    )


def _native() -> bytes:
    with ZipFile(io.BytesIO(ARCHIVE)) as archive:
        return archive.read(f"{RECEIPT}.xml")


def _group_payload(document: str, group: str) -> re.Match[str]:
    match = re.search(rf'<TABLE-GROUP ACLASS="\{{XBRL\}}{group}">.*?</TABLE-GROUP>', document, re.S)
    assert match is not None
    return match


def _changed_group(group: str, before: str, after: str) -> bytes:
    native = _native().decode()
    block = _group_payload(native, group)
    assert before in block[0]
    changed = native[: block.start()] + block[0].replace(before, after, 1) + native[block.end() :]
    storage = io.BytesIO()
    with ZipFile(storage, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(f"{RECEIPT}.xml", changed)
    return storage.getvalue()


def test_official_current_quarter_cash_flow_end_amount_and_report_attribution(
    tmp_path: Path,
) -> None:
    assert hashlib.sha256(ARCHIVE).hexdigest() == ORIGIN["archive_sha256"]
    assert hashlib.sha256(_native()).hexdigest() == ORIGIN["document_sha256"]
    result = inspect()

    assert result.status == "document_match", result.to_dict()
    value = result.value
    assert isinstance(value, CashValue)
    assert value.as_of == AS_OF and value.basis == "standalone"
    assert value.raw_amount.raw_value == "1,663,409,515" and value.raw_amount.unit == "천원"
    assert value.amount_krw == Decimal("1663409515000")
    assert getattr(value, "source_statement", None) == "cash_flow"
    assert value.evidence.receipt_number == RECEIPT
    assert value.evidence.document_sha256 == ORIGIN["document_sha256"]
    assert "{XBRL}CF_S" in value.evidence.locator
    assert value.evidence.locator.endswith("table[2]/tr[66]/td[2]")

    output = tmp_path / "cash-flow.xlsx"
    write_cash_report_workbook(result, output)
    with output.open("rb") as workbook:
        book = load_workbook(workbook)
        assert "현금흐름표 기말" in str(book.worksheets[0]["C3"].value)


def test_official_cash_flow_current_only_can_enter_latest_candidate_selection() -> None:
    key = CandidateKey(
        DISCLOSURE.corp_code, "cash", "cash-and-cash-equivalents", "standalone", "KRW"
    )
    result = read_cash_candidates(
        StoredCashReport(DISCLOSURE, ARCHIVE), key, "standalone", CHECKED, report_code="11013"
    )

    assert result.failure is None, result.failure
    assert [candidate.actual_date for candidate in result.candidates] == [AS_OF]
    assert "{XBRL}CF_S" in (result.candidates[0].source.locator or "")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Ⅶ.기말현금및현금성자산 (주33)", "Ⅶ.기초현금및현금성자산 (주33)"),
        (
            "제 66 기 3분기 2026.01.01 부터 2026.09.30 까지",
            "제 66 기 3분기 2026.01.01 부터 2026.09.29 까지",
        ),
        ("(단위 : 천원)", "(단위 : 미상)"),
    ],
)
def test_modified_cash_flow_without_usable_end_account_date_or_unit_stays_in_review(
    before: str, after: str
) -> None:
    result = inspect(_changed_group("CF_S", before, after))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_previous_balance_sheet_date_is_never_filled_with_current_cash_flow() -> None:
    result = inspect(actual_date=date(2025, 12, 31))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize("problem", ["duplicate", "unreadable"])
def test_present_but_ambiguous_balance_sheet_cash_never_uses_cash_flow_as_replacement(
    problem: str,
) -> None:
    section = _group_payload(_native().decode(), "BS_S")[0]
    row = re.search(
        r"<TR[^>]*>[^<\n]*(?:\s*[^<]*)?<TE[^>]*>\s*Ⅰ\.현금및예치금.*?</TR>", section, re.S
    )
    assert row is not None
    original = row[0]
    target = original.replace("현금및예치금", "현금및현금성자산").replace(
        "dart_CashAndDuefromBanks", "ifrs-full_CashAndCashEquivalents"
    )
    changed = target * 2 if problem == "duplicate" else target.replace("2,864,415,868", "확인불가")
    result = inspect(_changed_group("BS_S", original, changed))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None
