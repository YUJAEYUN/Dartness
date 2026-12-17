"""Reconstructed OpenDART excerpts. Check each filing independently, including corrections."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.contract import CashQuery, CashScope
from dartness.cash.extraction.candidates import StoredCashReport, read_cash_candidates
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosures.candidate import CandidateKey
from dartness.disclosures.types import Disclosure
from tests import FIXTURES as FIXTURES_ROOT

FIXTURES = FIXTURES_ROOT / "cash/filing-regressions"
AS_OF = date(2026, 9, 30)
CHECKED_AT = datetime(2026, 12, 17, tzinfo=UTC)


def _filing(receipt: str) -> StoredCashReport:
    source = json.loads((FIXTURES / "origin.json").read_text(encoding="utf-8"))["filings"][receipt]
    document = (FIXTURES / f"{receipt}.xml").read_bytes()
    assert sha256(document).hexdigest() == source["fixture_sha256"] != source["xml_sha256"]
    disclosure = Disclosure(
        receipt=receipt,
        corp_code=source["corp_code"],
        corp_name=source["company"],
        corp_cls="",
        stock_code="",
        report_name=source["report_name"],
        filed_on=date.fromisoformat(source["filed_on"]),
        filer_name="",
        remarks=source["remarks"],
    )
    assert disclosure.source_url == source["source_url"]
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(f"{receipt}.xml", document)
    return StoredCashReport(disclosure, buffer.getvalue())


@pytest.mark.parametrize(
    ("receipt", "scope", "balance", "closing", "difference"),
    [
        # 에스엘에스바이오 정정본에서 현금흐름표 금액만 바뀌었다.
        ("20261116001190", "standalone", 574_496_085, 611_796_085, -37_300_000),
        ("20261116002244", "standalone", 574_496_085, 574_496_085, 0),
        # 한성크린텍의 연결 잔액이 일치해도 법인 자체 금액은 보류한다.
        ("20261116001473", "standalone", 2_700_654_633, 15_168_707_230, -12_468_052_597),
        ("20261116001473", "consolidated", 10_323_402_156, 10_323_402_156, 0),
        # 셀레스트라의 두 금액은 모두 500억 원 미만이다.
        ("20261116000746", "standalone", 232_751_377, 292_306_395, -59_555_018),
        # 피델릭스는 정정 후에도 1원 차이가 남는다.
        ("20261029000004", "standalone", 35_579_320_193, 35_579_320_194, -1),
        ("20261112000218", "standalone", 35_579_320_193, 35_579_320_194, -1),
    ],
)
def test_filing_cash_candidates_and_statement_comparison(
    receipt: str, scope: CashScope, balance: int, closing: int, difference: int
) -> None:
    source = _filing(receipt)
    filing = source.disclosure
    key = CandidateKey(filing.corp_code, "cash", "cash-and-cash-equivalents", scope, "KRW")
    candidates = read_cash_candidates(source, key, scope, CHECKED_AT, report_code="11013")
    assert candidates.failure is None
    assert sorted(c.actual_date for c in candidates.candidates) == [date(2025, 12, 31), AS_OF]

    query = CashQuery(filing.corp_code, AS_OF, scope)
    result = inspect_cash_report(
        filing,
        query,
        scope,
        Decimal(50_000_000_000),
        source.archive,
        CHECKED_AT,
        report_code="11013",
    )
    comparison = result.statement_comparison
    assert comparison is not None and comparison.cash_flow is not None
    current = next(c for c in candidates.candidates if c.actual_date == AS_OF)
    assert current.source.locator == comparison.balance_sheet.evidence.locator
    assert current.source.document_sha256 == result.document_sha256
    member = "S" if scope == "standalone" else "C"
    for value, amount, group, row in (
        (comparison.balance_sheet, balance, "BS", 2),
        (comparison.cash_flow, closing, "CF", 3),
    ):
        assert value.query == query and value.basis == scope and value.as_of == AS_OF
        assert value.raw_amount.raw_value == f"{amount:,}" and value.raw_amount.unit == "원"
        assert value.amount_krw == amount and value.currency == "KRW"
        assert value.evidence.receipt_number == receipt
        assert value.evidence.document_sha256 == result.document_sha256
        assert f"{{XBRL}}{group}_{member}" in value.evidence.locator
        assert value.evidence.locator.endswith(f"table[2]/tr[{row}]/td[2]")

    audit = result.to_dict()
    assert audit["latest_correction_verified"] is False
    recorded = audit["statement_comparison"]
    assert isinstance(recorded, dict) and recorded["difference_krw"] == str(difference)
    if difference:
        assert recorded["status"] == "mismatch"
        assert (
            result.status == "needs_review" and result.failure == "cash_statement_amount_mismatch"
        )
        assert result.value is None and audit["amount_krw"] is None
        assert result.document_value == comparison.balance_sheet
    else:
        assert recorded["status"] == "matched"
        assert result.status == "document_non_match" and result.failure is None
        assert result.value == comparison.balance_sheet and audit["amount_krw"] == str(balance)
