"""Cross-checks must reject a mismatched XML archive or a misleading tagged cell."""

from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from test_cash_statement_comparison import BALANCE, FLOW, IFRS_CASH, inspect, paired_report
from test_latest_cash import NOW

from dartness.cash.contract import CashValue
from dartness.cash.verification.statements import compare_statements


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("CFY2026eTQA", "PFY2025eTQA"),
        (IFRS_CASH, "dart_CashAndDuefromBanks"),
        ('ANEGATED="N"', 'ANEGATED="Y"'),
        ('ACODE="', 'ACODE="bad" ACODE="'),
    ],
)
def test_conflicting_attributes_are_not_evidence_of_two_different_balances(
    old: str, new: str
) -> None:
    source = paired_report()
    name = source.disclosure.receipt + ".xml"
    with ZipFile(BytesIO(source.archive)) as archive:
        raw = archive.read(name).decode()
    assert raw.count(BALANCE) == 1
    buf = BytesIO()
    with ZipFile(buf, "w") as target:
        target.writestr(name, raw.replace(BALANCE, BALANCE.replace(old, new)))
    result = inspect(replace(source, archive=buf.getvalue()))
    comparison = result.statement_comparison
    assert comparison is None or comparison.status == "not_compared"
    assert result.failure != "cash_statement_amount_mismatch"


def test_other_document_cannot_supply_cash_flow_with_original_fingerprint() -> None:
    result = inspect(paired_report(FLOW.replace("292,306,395", "232,751,377")))
    assert isinstance(result.value, CashValue)
    other = paired_report()
    with ZipFile(BytesIO(other.archive)) as archive:
        document = archive.read(other.disclosure.receipt + ".xml")
    with pytest.raises(ValueError, match="cash_statement_document_mismatch"):
        compare_statements(document, result.value, NOW, report_code="11013")
