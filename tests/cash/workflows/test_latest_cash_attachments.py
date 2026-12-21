"""Synthetic Q3 disclosures and amounts, with DART's observed attachment menu structure.

The 2026-12-09 lists and main.do pages show [추가] for 20261116002191 (two reports)
and 20261113000864 (one). 20261116001077 shows a separate [정정] 20261116002092
under att, while family contains only the original. Receipt numbers below are synthetic.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.workflows.latest import LatestCashResult, latest_period_rows, query_latest_cash
from dartness.disclosures.types import Disclosure
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic

MAIN = "20261116001470"
UPDATE = "20261116001471"
TITLE = "분기보고서 (2026.09)"
ADDED = "[첨부추가]" + TITLE
CORRECTED = "[첨부정정]" + TITLE
OWN = f"""<option value="rcpNo={MAIN}&amp;dcmNo=11662823">
2026.11.16&nbsp; [추가] 분기검토보고서 </option>"""
GROUP = f"""<option value="rcpNo={MAIN}&amp;dcmNo=11662824">
2026.11.16&nbsp; [추가] 분기연결검토보고서 </option>"""
ORIGINAL = OWN.replace("[추가]", "")
REVISION = f"""<option value="rcpNo={UPDATE}&amp;dcmNo=11662322">
2026.11.16&nbsp; [정정] 분기검토보고서 </option>"""


def check(
    options: str,
    *,
    separate_receipt: bool = False,
    family_extra: str = "",
    latest: bool = True,
) -> LatestCashResult:
    report = synthetic(True)
    main = replace(
        report.disclosure,
        report_name=TITLE if separate_receipt else ADDED,
        remarks="정" if separate_receipt else "",
    )
    rows: tuple[Disclosure, ...] = (main,)
    if separate_receipt:
        rows += (replace(main, receipt=UPDATE, report_name=CORRECTED, remarks=""),)
    report = replace(report, disclosure=main)
    observed = body(report)
    html = observed.payload.decode().replace("</select>", family_extra + "</select>")
    html += '<select id="att"><option value="null">+첨부선택+</option>' + options + "</select>"
    result = query_latest_cash(
        request(None),
        CORP,
        "standalone",
        Decimal(650),
        history_for(rows),
        (report,),
        (replace(observed, payload=html.encode()),),
        latest_period_only=latest,
    )
    assert result.history.replay(result.request.run.executed_at).items == rows
    return result


@pytest.mark.parametrize(
    "options,separate",
    [(OWN, False), (OWN + GROUP, False), (REVISION + ORIGINAL, True)],
    ids=["own-added", "own-and-group-added", "separate-correction"],
)
def test_only_the_listed_body_supplies_cash_after_a_verified_review_attachment(
    options: str, separate: bool
) -> None:
    result = check(options, separate_receipt=separate)
    assert result.status == "document_match" and result.reason is None
    assert result.report is not None and result.report.disclosure.receipt == MAIN
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2026, 9, 30)
    assert result.report.value.amount_krw == Decimal(700)
    assert result.validity is not None
    assert result.validity["family_receipts"] == [MAIN]
    assert result.validity["attachment_receipts"] == [UPDATE if separate else MAIN]


@pytest.mark.parametrize(
    "options,separate",
    [
        ("", False),
        (ORIGINAL, False),
        (OWN.replace(MAIN, UPDATE), False),
        (OWN.replace("11.16", "11.17"), False),
        (OWN.replace("분기검토보고서", "분기보고서"), False),
        (OWN.replace("dcmNo=", "wrong="), False),
        (OWN.replace("<option ", "<option selected "), False),
        (OWN + OWN, False),
        (OWN + GROUP.replace("11662824", "11662823"), False),
        (OWN + "</select><select id='att'>" + GROUP, False),
        (REVISION, True),
        (REVISION.replace(UPDATE, MAIN) + ORIGINAL, True),
        (REVISION.replace("[정정]", "[추가]") + ORIGINAL, True),
        (REVISION.replace("분기검토보고서", "분기연결검토보고서") + ORIGINAL, True),
    ],
    ids=[
        "no-attachment",
        "missing-marker",
        "wrong-receipt",
        "wrong-day",
        "main-filing",
        "wrong-document-key",
        "attachment-selected",
        "duplicate-option",
        "duplicate-document",
        "duplicate-menu",
        "missing-original",
        "unlisted-correction",
        "wrong-marker",
        "different-kind",
    ],
)
def test_attachment_label_alone_cannot_certify_an_unchanged_body(
    options: str, separate: bool
) -> None:
    result = check(options, separate_receipt=separate)
    assert result.status == "needs_review" and result.reason == "attachment_history_mismatch"
    assert result.report is None and not result.sources


def test_review_attachment_cannot_hide_a_body_change_or_clear_full_archive_selection() -> None:
    extra = (
        f'<option value="rcpNo={UPDATE}" title="분기보고서">2026.11.16 [정정]분기보고서</option>'
    )
    changed = check(REVISION + ORIGINAL, separate_receipt=True, family_extra=extra)
    assert changed.reason == "body_listing_history_mismatch" and changed.report is None
    full = check(OWN, latest=False)
    assert full.reason == "unsupported_periodic_filing" and full.report is None


@pytest.mark.parametrize("other", [TITLE, ADDED, "[기재정정]" + TITLE, CORRECTED])
def test_mixed_updates_or_an_unmarked_original_cannot_be_reclassified(other: str) -> None:
    main = synthetic(True).disclosure
    extra = replace(main, receipt=UPDATE, report_name=other)
    rows = (main, extra) if other == CORRECTED else (replace(main, report_name=ADDED), extra)
    with pytest.raises(ValueError, match="unsupported_periodic_filing"):
        latest_period_rows(rows)
