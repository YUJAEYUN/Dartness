"""Synthetic annual disclosures based on the att and family menus of the 2025 filings.

The main pages for 20260316001360, 20260323000900 and 20260318001150 show respectively
an added treasury-share report, a revised controls report and a revised group audit.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.contract import CashBasis, CashValue
from dartness.cash.workflows.latest import LatestCashResult, query_latest_cash
from dartness.disclosures.types import Disclosure
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic

ORIGINAL = "20260318001192"
REVISION = "20260324000268"
ANNUAL = "사업보고서 (2025.12)"
CONTROLS = "내부회계관리제도운영보고서"
GROUP = "연결감사보고서"
TREASURY = "자기주식보고서"


def annual(
    kind: str, before: str = "", after: str = "", *, basis: CashBasis = "standalone"
) -> LatestCashResult:
    added = kind == TREASURY
    group = kind == GROUP
    report = synthetic(False)
    row = replace(
        report.disclosure,
        report_name="[첨부추가]" + ANNUAL if added else ANNUAL,
        remarks="" if added else "정연" if group else "정",
    )
    rows: tuple[Disclosure, ...] = (row,)
    if not added:
        rows += (
            replace(
                row,
                receipt=REVISION,
                report_name="[첨부정정]" + ANNUAL,
                remarks="연" if group else "",
                filed_on=date(2026, 3, 24),
            ),
        )
    report = replace(report, disclosure=row)
    original = ["감사보고서", "감사의감사보고서", "내부감시장치에대한감사의의견서", CONTROLS]
    if group:
        original.append(GROUP)
    original.extend(["영업보고서", "정관"])
    receipt = ORIGINAL if added else REVISION
    label = "2026.06.29 [추가]" if added else "2026.03.24 [정정]"
    menu = f'<option value="rcpNo={receipt}&amp;dcmNo=11451722">{label} {kind}</option>'
    for index, name in enumerate(original):
        menu += (
            f'<option value="rcpNo={ORIGINAL}&amp;dcmNo=1112854{index}">'
            f"2026.03.18&nbsp; {name}</option>"
        )
    if before:
        assert before in menu
        menu = menu.replace(before, after, 1)
    observed = body(report)
    html = '<select id="att"><option value="null">+첨부선택+</option>' + menu + "</select>"
    return query_latest_cash(
        request(None),
        CORP,
        basis,
        Decimal(650),
        history_for(rows),
        (report,),
        (replace(observed, payload=observed.payload + html.encode()),),
        latest_period_only=True,
    )


@pytest.mark.parametrize("kind", [TREASURY, CONTROLS, GROUP])
def test_annual_attachment_only_update_with_one_confirmed_main(kind: str) -> None:
    result = annual(kind)
    assert result.status == "document_match"
    assert result.report is not None and result.report.disclosure.receipt == ORIGINAL
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2025, 12, 31)
    assert result.report.value.amount_krw == Decimal(700)
    assert result.validity is not None and result.validity["family_receipts"] == [ORIGINAL]
    expected = ORIGINAL if kind == TREASURY else REVISION
    assert result.validity["attachment_receipts"] == [expected]


@pytest.mark.parametrize(
    "kind,before,after",
    [
        (TREASURY, "2026.06.29", "2026.03.17"),
        (TREASURY, "2026.06.29", "2026.12.30"),
        (TREASURY, TREASURY, "사업보고서"),
        (TREASURY, ORIGINAL, REVISION),
        (CONTROLS, REVISION, ORIGINAL),
        (CONTROLS, "2026.03.24", "2026.03.23"),
        (CONTROLS, "[정정] " + CONTROLS, "[정정] 감사보고서"),
        (GROUP, "2026.03.18&nbsp; " + GROUP, "2026.03.18&nbsp; 기타"),
        (GROUP, "[정정]", "[추가]"),
    ],
)
def test_an_unverified_annual_attachment_still_blocks_the_cash_result(
    kind: str, before: str, after: str
) -> None:
    result = annual(kind, before, after)
    assert result.status == "needs_review" and result.reason == "attachment_history_mismatch"
    assert result.report is None and not result.sources


def test_a_revised_group_audit_cannot_clear_a_consolidated_query() -> None:
    result = annual(GROUP, basis="consolidated")
    assert result.status == "needs_review" and result.reason == "unsupported_periodic_filing"
    assert result.report is None and not result.sources and result.validity is None
