"""Change only a synthetic copy of a corrected filing, never the archived answers."""

from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from dartness.cash.verification.statement_review import statement_review_task
from dartness.cash.workflows.latest import BodyObservation, CorrectionPair, query_latest_cash
from tests.cash.corrections.test_native_correction import INPUTS, A, B
from tests.cash.workflows.test_latest_cash import CORP, NOW, history_for, request


def test_a_verified_correction_with_inconsistent_statements_keeps_both_cells_on_hold() -> None:
    original = replace(A, disclosure=replace(A.disclosure, report_name="사업보고서 (2025.12)"))
    name = B.disclosure.receipt + ".xml"
    with ZipFile(BytesIO(B.archive)) as source:
        xml = source.read(name)
    before, after = xml.split(b"{XBRL}CF_S", 1)
    original_amount = b">69,787,650</TE>"
    assert original_amount in after
    changed = after.replace(original_amount, b">69,787,651</TE>", 1)
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as target:
        target.writestr(name, before + b"{XBRL}CF_S" + changed)
    corrected = replace(
        B,
        disclosure=replace(B.disclosure, report_name="[기재정정]사업보고서 (2025.12)"),
        archive=buffer.getvalue(),
    )
    result = query_latest_cash(
        request(),
        CORP,
        "separate",
        Decimal(0),
        history_for((original.disclosure, corrected.disclosure)),
        (original, corrected),
        (BodyObservation(B.disclosure.receipt, INPUTS.correction_main, NOW),),
        (CorrectionPair(A.disclosure.receipt, B.disclosure.receipt, INPUTS),),
    )
    assert result.status == "needs_review"
    assert result.reason == "cash_statement_amount_mismatch"
    assert result.validity is not None and "correction_binding" in result.validity
    assert result.report is not None and result.report.disclosure == corrected.disclosure
    assert result.report.value is None
    comparison = result.report.statement_comparison
    assert comparison is not None and comparison.cash_flow is not None
    assert comparison.balance_sheet.amount_krw == 69787650000
    assert comparison.cash_flow.amount_krw == 69787651000
    assert statement_review_task(result.report, corrected.archive) is not None
