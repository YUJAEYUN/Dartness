"""Synthetic statements and XBRL based on Daishin's 20261113001261 filing (#269).

4-1 (XML 76996–76998) has 현금및예치금, a different account. The 4-4 closing
cell (78589–78591) gives 1,663,409,515 thousand won. XBRL line 60636 uses
the same IFRS concept, separate instant context and decimals, with no DART
closing fact. The issuer, filing history, other cells and mutations are synthetic.
"""

from decimal import Decimal

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.workflows.crosscheck import XbrlSource
from dartness.cash.workflows.latest import LatestCashResult, query_latest_cash
from tests.cash.verification.test_cash_statement_comparison import (
    CONTEXT,
    DART_CLOSING,
    FLOW,
    IFRS_CASH,
)
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_latest_cash_guards import archive_with
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import PERIOD_END, fact, instance

_CLOSING = (
    FLOW.replace(DART_CLOSING, IFRS_CASH)
    .replace("단위 : 원", "단위 : 천원")
    .replace('ADECIMAL="0"', 'ADECIMAL="-3"')
    .replace("292,306,395", "1,663,409,515")
)
_WON = "1663409515000"
_STANDARD = fact(_WON, decimals="-3")
_ENDING = fact(_WON, name="dart:CashAndCashEquivalentsAtEndOfPeriodCf")


def _instance(facts: str, context_id: str = CONTEXT) -> bytes:
    xml = instance(facts, corp_code=CORP)
    return xml.replace(b'"own"', f'"{context_id}"'.encode())


def _query(xml: bytes, flow: str = _CLOSING) -> LatestCashResult:
    report = archive_with(synthetic(True), "현금및현금성자산".encode(), "현금및예치금".encode())
    report = archive_with(report, b"</BODY>", flow.encode() + b"</BODY>")
    xbrl = archive({f"entity{CORP}_{PERIOD_END}.xbrl": xml})
    return query_latest_cash(
        request(None),
        CORP,
        "standalone",
        Decimal("50000000000"),
        history_for((report.disclosure,)),
        (report,),
        (body(report),),
        latest_period_only=True,
        xbrl=XbrlSource(report.disclosure.receipt, "11014", xbrl),
    )


@pytest.mark.parametrize(
    "xml",
    [
        pytest.param(_instance(_STANDARD), id="standard-cash-on-closing-cell"),
        pytest.param(_instance(_ENDING, "own"), id="existing-dedicated-closing-only"),
    ],
)
def test_xbrl_verifies_the_native_closing_without_a_balance_sheet_cash_row(xml: bytes) -> None:
    result = _query(xml)
    assert result.status == "document_match", result.reason
    assert result.report is not None and isinstance(result.report.value, CashValue)
    value = result.report.value
    assert value.source_statement == "cash_flow" and "{XBRL}CF_S" in value.evidence.locator
    assert value.basis == "standalone" and value.as_of == PERIOD_END
    assert value.raw_amount.raw_value == "1,663,409,515" and value.raw_amount.unit == "천원"
    assert value.amount_krw == Decimal(_WON)
    assert result.validity and isinstance(result.validity["xbrl"], dict)
    assert result.validity["xbrl"]["status"] == "matched"


@pytest.mark.parametrize(
    "xml",
    [
        pytest.param(_instance(_STANDARD * 2), id="duplicate"),
        pytest.param(_instance(fact("1663409515001", decimals="-3")), id="one-won"),
        pytest.param(_instance(_STANDARD, "own"), id="different-context-id-same-instant"),
        pytest.param(_instance(fact(_WON)), id="different-decimals"),
        pytest.param(_instance(_STANDARD).replace(b"2026-09-30", b"2026-06-30"), id="prior"),
        pytest.param(_instance(fact(_WON, unit="usd", decimals="-3")), id="usd"),
        pytest.param(
            _instance(_STANDARD).replace(b":SeparateMember", b":ConsolidatedMember"),
            id="consolidated-despite-matching-context-id",
        ),
        pytest.param(
            _instance(fact(_WON, name="dart:CashAndDuefromBanks", decimals="-3")),
            id="other-concept",
        ),
        pytest.param(_instance(_STANDARD).replace(CORP.encode(), b"00000002"), id="issuer"),
        pytest.param(
            _instance(_STANDARD + _ENDING.replace(_WON, "1663409515001")),
            id="conflicting-dedicated-closing",
        ),
    ],
)
def test_unverified_or_conflicting_xbrl_cannot_confirm_the_closing(xml: bytes) -> None:
    result = _query(xml)
    assert result.status == "needs_review" and result.reason
    assert result.report is None
    assert result.validity and isinstance(result.validity["xbrl"], dict)
    assert result.validity["xbrl"]["status"] == "needs_review"


def test_standard_fact_cannot_replace_a_missing_cash_flow_statement() -> None:
    result = _query(_instance(_STANDARD), flow="")
    assert result.status == "needs_review" and result.reason
    assert result.report is None


def test_another_context_id_for_the_same_cash_balance_is_still_a_duplicate() -> None:
    xml = _instance(_STANDARD + fact(_WON, context="group", decimals="-3"))
    result = _query(xml.replace(b":ConsolidatedMember", b":SeparateMember"))
    assert result.status == "needs_review" and result.reason == "xbrl_duplicate_cash_facts"
    assert result.report is None


def test_a_detail_in_a_different_dimension_cannot_replace_the_closing_balance() -> None:
    xml = _instance(_STANDARD + fact("2000", context="group", decimals="-3"))
    separate_detail = xml.replace(
        b":ConsolidatedMember",
        b""":SeparateMember</xbrldi:explicitMember>
        <xbrldi:explicitMember dimension="ext:DepositAxis">ext:BankMember""",
    )
    result = _query(separate_detail)
    assert result.status == "document_match"
    assert result.report is not None and isinstance(result.report.value, CashValue)
    assert result.report.value.amount_krw == Decimal(_WON)
