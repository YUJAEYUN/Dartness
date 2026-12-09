"""Source-fixed acceptance checks for #198, with the current public entry as the red baseline.

A future workflow can supply a tool-discovered candidate to its public verifier
and reuse the acceptance assertions below. The baseline fixes no discovery order.
"""

import hashlib
import io
import json
import re
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

import pytest

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.result import CashReportResult
from dartness.cash_report import inspect_cash_report
from dartness.disclosures.types import Disclosure

SOURCES = Path(__file__).parent / "fixtures/cash/own-balance-format"
ORIGINS = json.loads((SOURCES / "origin.json").read_text())
AS_OF = date(2025, 12, 31)
CHECKED = datetime(2026, 12, 9, tzinfo=UTC)
MINIMUM = Decimal("50000000000")
TABLE = re.compile(r"<TABLE(?:\s[^>]*)?>.*?</TABLE>", re.DOTALL)


def assert_verified_own_cash(
    result: CashReportResult,
    document: bytes,
    amount: str,
    table_lines: tuple[int, int],
    receipt: str,
    source_url: str,
) -> None:
    assert result.status == "document_non_match", result.to_dict()["failure"]
    assert isinstance(result.value, CashValue)
    value = result.value
    assert value.amount_krw == Decimal(amount.replace(",", ""))
    assert value.raw_amount.raw_value == amount
    assert value.raw_amount.unit == "원"
    assert value.currency == "KRW"
    assert value.as_of == AS_OF
    assert value.basis == value.query.scope == "standalone"
    assert value.evidence.receipt_number == receipt
    assert value.evidence.source_url == source_url
    assert value.evidence.document_sha256 == hashlib.sha256(document).hexdigest()

    assert result.section is not None
    source = document.decode("utf-8")
    start, end = table_lines
    own_balance_table = "\n".join(source.split("\n")[start - 1 : end])
    assert result.section.text in source
    assert own_balance_table in result.section.text
    assert own_balance_table.count(amount) == 1
    locator = value.evidence.locator
    position = re.search(r"table\[([1-9]\d*)\]/tr\[([1-9]\d*)\]/td\[([1-9]\d*)\]", locator)
    if position:
        table, row, column = (int(index) - 1 for index in position.groups())
        located_table = TABLE.findall(result.section.text)[table]
        assert located_table == own_balance_table
        cells = ElementTree.fromstring(located_table).findall(".//TR")[row].findall("TD")
        assert "".join(cells[0].itertext()).strip() == "현금및현금성자산"
        assert "".join(cells[column].itertext()).strip() == amount
    else:
        # The existing reviewed-cell evidence expresses the same location as a source span.
        span = re.search(r"value=node\[\d+\] chars\[(\d+):(\d+)\]", locator)
        assert span is not None, locator
        left, right = map(int, span.groups())
        table_at = result.section.text.index(own_balance_table)
        assert table_at <= left < right <= table_at + len(own_balance_table)
        assert amount in result.section.text[left:right]


@pytest.mark.parametrize(
    "receipt,code,name,amount,table_lines",
    [
        pytest.param(
            "20260320000836", "01063556", "질경이", "1,633,959,518", (14183, 14512), id="gilgyungyi"
        ),
        pytest.param(
            "20260323000522", "01156795", "프로젠", "515,417,398", (5966, 6309), id="progen"
        ),
        pytest.param(
            "20260313000656", "00393618", "제노텍", "708,761,334", (3649, 3894), id="genotech"
        ),
    ],
)
def test_verified_cash_in_own_balance_sheet(
    receipt: str, code: str, name: str, amount: str, table_lines: tuple[int, int]
) -> None:
    authority = ORIGINS[receipt]
    archive = (SOURCES / f"{receipt}.zip").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == authority["archive_sha256"]
    with zipfile.ZipFile(io.BytesIO(archive)) as original:
        document = original.read(receipt + ".xml")
    assert hashlib.sha256(document).hexdigest() == authority["main_document_sha256"]

    published = date.fromisoformat(f"{receipt[:4]}-{receipt[4:6]}-{receipt[6:8]}")
    disclosure = Disclosure(receipt, code, name, "", "", "사업보고서", published, name, "")
    result = inspect_cash_report(
        disclosure, CashQuery(code, AS_OF, "standalone"), "standalone", MINIMUM, archive, CHECKED
    )
    assert_verified_own_cash(
        result, document, amount, table_lines, receipt, authority["source_url"]
    )


def test_conflicting_balance_sheet_period_stays_under_review() -> None:
    # 판도라티비 본문 15629~15658행의 기준일과 금액 머리글에서 기수가 충돌한다.
    archive = (SOURCES / "20260323001293.zip").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == ORIGINS["20260323001293"]["archive_sha256"]
    disclosure = Disclosure(
        "20260323001293",
        "00541862",
        "판도라티비",
        "N",
        "202960",
        "사업보고서 (2025.12)",
        date(2026, 3, 23),
        "판도라티비",
        "연",
    )
    result = inspect_cash_report(
        disclosure,
        CashQuery(disclosure.corp_code, AS_OF, "standalone"),
        "standalone",
        MINIMUM,
        archive,
        CHECKED,
    )
    assert result.status == "needs_review"
    assert not isinstance(result.value, CashValue)
    assert result.to_dict()["amount_krw"] is None
