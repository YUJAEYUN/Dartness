"""Modified Daishin 2026 Q3 excerpts, based on the saved filing and its origin.json."""

from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.result import CashReportResult
from tests.cash.extraction.test_cash_flow_evidence import (
    AS_OF,
    RECEIPT,
    _group_payload,
    _native,
    inspect,
)


@pytest.fixture(scope="module")
def excerpt() -> tuple[str, str, str]:
    """Keep the official cover and both standalone statements for source selection."""
    document = _native().decode()
    cover = document[: document.index("</COVER>") + len("</COVER>")]
    return cover, _group_payload(document, "BS_S")[0], _group_payload(document, "CF_S")[0]


def _inspect(cover: str, balance: str, flow: str) -> CashReportResult:
    storage = BytesIO()
    with ZipFile(storage, "w") as archive:
        archive.writestr(f"{RECEIPT}.xml", cover + balance + flow + "</BODY></DOCUMENT>")
    return inspect(storage.getvalue())


def test_conflicting_balance_title_blocks_cash_flow_fallback(excerpt: tuple[str, str, str]) -> None:
    cover, balance, flow = excerpt
    assert balance.count("재무상태표</TE>") == 1
    changed = balance.replace("재무상태표</TE>", "재무상태표</TE></TR><TR><TE>연결재무상태표</TE>")
    result = _inspect(cover, changed, flow)
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param("(단위 : 천원)", "(단위 : 천원)</TE></TR><TR><TE>(단위：원)", id="units"),
        pytest.param(
            "현금흐름표</TE>", "현금흐름표</TE></TR><TR><TE>연결현금흐름표</TE>", id="scope"
        ),
        # Change both the period label and the matching column header, keeping 2025 earlier.
        pytest.param("제 65 기 3분기", "제 67 기 3분기", id="term-order"),
        pytest.param("1,663,409,515", "1,663,409,515.123", id="precision-minus-three"),
    ],
)
def test_cash_flow_conflict_withholds_amount(
    excerpt: tuple[str, str, str], before: str, after: str
) -> None:
    cover, balance, flow = excerpt
    assert before in flow
    result = _inspect(cover, balance, flow.replace(before, after))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def _assert_cash_flow(result: CashReportResult, raw: str, won: str) -> None:
    assert result.status == "document_match", result.to_dict()
    value = result.value
    assert isinstance(value, CashValue)
    assert value.source_statement == "cash_flow"
    assert value.basis == "standalone" and value.as_of == AS_OF
    assert value.raw_amount.raw_value == raw and value.raw_amount.unit == "천원"
    assert value.amount_krw == Decimal(won)
    assert value.evidence.locator.endswith("table[2]/tr[66]/td[2]")


def test_single_fullwidth_cash_flow_unit(excerpt: tuple[str, str, str]) -> None:
    cover, balance, flow = excerpt
    assert flow.count("(단위 : 천원)") == 1
    result = _inspect(cover, balance, flow.replace("(단위 : 천원)", "(단위：천원)"))
    _assert_cash_flow(result, "1,663,409,515", "1663409515000")


def test_thousand_won_cash_flow_with_won_precision(excerpt: tuple[str, str, str]) -> None:
    cover, balance, flow = excerpt
    (cell,) = (line for line in flow.splitlines() if ">1,663,409,515</TE>" in line)
    assert 'ADECIMAL="-3"' in cell
    changed = cell.replace('ADECIMAL="-3"', 'ADECIMAL="0"').replace(
        "1,663,409,515", "1,663,409,515.123"
    )
    result = _inspect(cover, balance, flow.replace(cell, changed))
    _assert_cash_flow(result, "1,663,409,515.123", "1663409515123")


@pytest.mark.parametrize(
    ("group", "before", "after"),
    [
        ("balance", "4-1. 재무상태표</TITLE>", "4-1. 연결재무상태표</TITLE>"),
        ("flow", "4-4. 현금흐름표</TITLE>", "4-4. 연결현금흐름표</TITLE>"),
        ("flow", "<TABLE ", "<P>(단위：원)</P><TABLE "),
        ("balance", "<TABLE ", "<P>(단위：원)</P><TABLE "),
    ],
)
def test_group_context_cannot_contradict_the_table(
    excerpt: tuple[str, str, str], group: str, before: str, after: str
) -> None:
    cover, balance, flow = excerpt
    statement = balance if group == "balance" else flow
    assert before in statement
    changed = statement.replace(before, after, 1)
    result = _inspect(
        cover, changed if group == "balance" else balance, changed if group == "flow" else flow
    )
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None
