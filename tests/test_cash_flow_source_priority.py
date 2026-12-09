"""The original cash-flow proof cannot override the balance sheet or its own metadata."""

import re
from decimal import Decimal

from test_cash_flow_evidence import (
    ARCHIVE,
    AS_OF,
    CHECKED,
    DISCLOSURE,
    MINIMUM,
    _changed_group,
    _group_payload,
    _native,
    inspect,
)

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.workflows.financial_api import query_cash_financial_api


def test_balance_sheet_cash_is_preferred_to_a_different_cash_flow_amount() -> None:
    section = _group_payload(_native().decode(), "BS_S")[0]
    row = re.search(r"<TR[^>]*>\s*<TE[^>]*>\s*Ⅰ\.현금및예치금.*?</TR>", section, re.S)
    assert row is not None
    original = row[0]
    balance = original.replace("현금및예치금", "현금및현금성자산").replace(
        "dart_CashAndDuefromBanks", "ifrs-full_CashAndCashEquivalents"
    )
    result = inspect(_changed_group("BS_S", original, balance))
    value = result.value
    assert result.status == "document_match" and isinstance(value, CashValue)
    assert value.amount_krw == Decimal("2864415868000")
    assert value.source_statement == "balance_sheet"
    assert "{XBRL}BS_S" in value.evidence.locator


def test_cash_flow_half_year_context_disagrees_with_verified_third_quarter() -> None:
    current_cell = 'ACODE="ifrs-full_CashAndCashEquivalents" ACONTEXT="CFY2026eTQA_'
    changed = _changed_group("CF_S", current_cell, current_cell.replace("eTQA", "eHYA"))
    result = inspect(changed)
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_balance_sheet_api_keeps_cash_flow_proof_without_a_fetch() -> None:
    def forbidden_fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        raise AssertionError("the balance-sheet API cannot replace an official cash-flow value")

    result = query_cash_financial_api(
        DISCLOSURE,
        CashQuery(DISCLOSURE.corp_code, AS_OF),
        "standalone",
        MINIMUM,
        "2026",
        ARCHIVE,
        CHECKED,
        fetch=forbidden_fetch,
        report_code="11014",
    )
    value = result.report.value
    assert result.report.status == "document_match" and isinstance(value, CashValue)
    assert value.amount_krw == Decimal("1663409515000")
    assert value.source_statement == "cash_flow"
    assert result.fallback_reason == "api_cash_flow_document_only"
