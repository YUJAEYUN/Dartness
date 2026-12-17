"""Explicit contradictions in modified annual report cells must survive API fallback."""

import pytest

from dartness.disclosures.section import find_balance_section
from tests.cash.workflows.test_cash_financial_api import query
from tests.cash.workflows.test_cash_report import D, main_bytes, packed


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (">재무상태표</TE>", ">연결재무상태표</TE>"),
        ("2024.12.31 현재", "2023.01.01 현재"),
        ("(단위 : 원)", "(단위 : 천원)"),
    ],
    ids=["opposite-basis", "reversed-terms", "cell-scale-conflict"],
)
def test_api_cannot_rescue_a_contradictory_balance_sheet(before: str, after: str) -> None:
    raw = main_bytes()
    section = find_balance_section(raw, D.corp_code, "standalone").text
    assert section.count(before) == 1
    changed = raw.replace(section.encode(), section.replace(before, after).encode())
    result, calls = query(archive=packed(changed))
    assert result.report.status == "needs_review"
    assert result.report.to_dict()["amount_krw"] is None
    assert calls == []
