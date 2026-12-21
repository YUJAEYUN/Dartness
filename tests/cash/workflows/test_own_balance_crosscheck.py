"""One legal entity, one year. Equal XBRL cannot erase a conflicting native closing."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.workflows.crosscheck import XbrlSource
from dartness.cash.workflows.latest import query_latest_cash
from tests.cash.extraction.test_own_flow import _DOCUMENT, _FLOW
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_universe_xbrl import absent_xbrl
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import fact, instance

_BALANCE = """<TABLE><TR><TD>재무상태표</TD></TR></TABLE>
<TABLE>
<TR><TD COLSPAN="2">제8(당)기말 2025년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제7(전)기말 2024년 12월 31일 현재</TD></TR>
<TR><TD>주식회사 가람</TD><TD>(단위 : 천원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH><TH>제8(당)기말</TH><TH>제7(전)기말</TH></TR>
<TR><TD>현금및현금성자산</TD><TD>1,234</TD><TD>9,876</TD></TR>
</TABLE>"""


@pytest.mark.parametrize("missing", [True, False])
@pytest.mark.parametrize("closing", ["1,234", "1,235"])
def test_native_closing_remains_binding_with_or_without_xbrl(missing: bool, closing: str) -> None:
    report = synthetic(False)
    receipt = report.disclosure.receipt
    start = _DOCUMENT.index("<TABLE>")
    raw = (
        _DOCUMENT[:start] + _BALANCE + _DOCUMENT[_DOCUMENT.index(_FLOW) :].replace("1,234", closing)
    )
    raw = raw.replace("12345678", CORP)
    report = replace(report, archive=archive({receipt + ".xml": raw.encode()}))
    end = date(2025, 12, 31)
    xbrl = archive(
        {f"entity{CORP}_{end}.xbrl": instance(fact("1234000"), corp_code=CORP, period_end=end)}
    )
    result = query_latest_cash(
        request(None),
        CORP,
        "standalone",
        Decimal(1234000),
        history_for((report.disclosure,)),
        (report,),
        (body(report),),
        latest_period_only=True,
        xbrl=XbrlSource(receipt, "11011", absent_xbrl("014") if missing else xbrl),
    )
    if closing == "1,234":
        assert result.status == "document_match", result.reason
        assert result.validity and isinstance(result.validity["xbrl"], dict)
        assert result.validity["xbrl"]["status"] == ("native_pair" if missing else "matched")
    else:
        assert result.status == "needs_review" and result.report is None
        assert result.reason == "xbrl_own_flow_amount_mismatch"
