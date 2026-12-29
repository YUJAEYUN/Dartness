"""Modified Kayang Q3 replay with reduced DART notices from the December survey.

Keep the cover and standalone BS_S/CF_S from each report. The balance comes
from 20261116002257, as documented in kayang-2026-q3/origin.json.
These are development examples, not complete filings for the other issuers.
"""

from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.contract import CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import CorrectionPair, LatestCashResult
from tests.cash.corrections import test_same_day_cash_correction as source
from tests.cash.corrections.test_native_correction import modified_archive
from tests.corrections.test_errata_paragraphs import notice

official_pair = source.official_pair
type Case = tuple[source.Inputs, CorrectionPair]


def _excerpt(report: StoredCashReport) -> StoredCashReport:
    with ZipFile(BytesIO(report.archive)) as archive:
        xml = archive.read(report.disclosure.receipt + ".xml")
    tables = []
    for group in (b"BS_S", b"CF_S"):
        start = xml.index(b'<TABLE-GROUP ACLASS="{XBRL}' + group + b'">')
        end = xml.index(b"</TABLE-GROUP>", start) + len(b"</TABLE-GROUP>")
        tables.append(xml[start:end])
    body = xml[xml.index(b"</COVER>") + len(b"</COVER>") : xml.index(b"</BODY>")]
    return modified_archive(report, body, b"".join(tables))


@pytest.fixture(scope="module")
def quarterly_pair(official_pair: Case) -> Case:
    (history, reports, bodies), pair = official_pair
    return (history, tuple(map(_excerpt, reports)), bodies), pair


def _page(
    *, native: bool, after: str = "주2)", appendix: str = "", target: str = "분기보고서"
) -> bytes:
    template = notice("오기 수정", native=native).decode()
    template = template.replace("2026년 11월 30일", "2026년 11월 16일")
    template = template.replace("2026년 11월 13일", "2026년 11월 16일")
    template = template.replace("분기보고서", target)
    template = template.replace("<td>1</td><td>123</td>", f"<td>주1)</td><td>{after}</td>")
    return (template + appendix).encode()


def _replay(case: Case, native: bytes, viewer: bytes) -> LatestCashResult:
    (history, (original, correction), bodies), pair = case
    with ZipFile(BytesIO(correction.archive)) as archive:
        xml = archive.read(source.CORRECTION + ".xml")
    section = xml[xml.index(b"<CORRECTION>") : xml.index(b"</CORRECTION>")]
    edited = modified_archive(correction, section, b"<CORRECTION>" + native)
    evidence = replace(pair, web=replace(pair.web, errata_html=viewer))
    return source.replay((history, (original, edited), bodies), (evidence,))


def _assert_corrected(result: LatestCashResult) -> None:
    assert result.status == "document_non_match", result.reason
    assert result.report is not None and result.report.disclosure.receipt == source.CORRECTION
    value = result.report.value
    assert isinstance(value, CashValue)
    assert value.as_of == source.AS_OF and value.basis == "standalone"
    assert value.amount_krw == 10_755_725_263 and value.raw_amount.unit == "원"
    assert result.to_dict()["latest_correction_verified"] is True


def _assert_held(result: LatestCashResult, reason: str = "native_web_errata_mismatch") -> None:
    assert result.status == "needs_review" and result.report is None
    assert result.reason == "correction_binding_unresolved:" + reason
    audit = result.to_dict()
    assert audit["selected_receipt"] is None and audit["latest_correction_verified"] is False


@pytest.mark.parametrize(
    "target",
    [
        "분기보고서 (2026. 09)",  # 아티스트컴퍼니 20261123000121
        "분 기 보 고 서",  # 바디텍메드 20261117000126
    ],
    ids=["space-after-period", "spaced-kind"],
)
def test_target_spacing_keeps_the_report_kind_and_period(quarterly_pair: Case, target: str) -> None:
    _assert_corrected(
        _replay(quarterly_pair, _page(native=True), _page(native=False, target=target))
    )


def test_spaced_target_month_cannot_substitute_the_filing_month(quarterly_pair: Case) -> None:
    # 현대해상 20261130001541 gives November despite the September quarter. Add a space.
    viewer = _page(native=False, target="분기보고서 (2026. 11)")
    _assert_held(_replay(quarterly_pair, _page(native=True), viewer), "report_period_mismatch")


# 아이로보틱스 20261116001703, 정정 후. The viewer inserts two breaks before labels.
INCOME = "금융수익 : 49,162,487금융비용 : 425,363,694총포괄손익 : (1,583,751,540)"
WRAPPED = "금융수익 : 49,162,487<BR/>금융비용 : 425,363,694<BR/>총포괄손익 : (1,583,751,540)"


@pytest.mark.parametrize(
    "native,viewer",
    [
        (INCOME, WRAPPED),
        # 엑시온그룹 20261208000384, 정정 후.
        ("발생사유 : 주5)2) 주5) 당사는", "발생사유 : 주5)<BR/><BR/>2) 주5) 당사는"),
        # 대진첨단소재 20261201000423, adjacent inline elements on separate XML lines.
        ("<SPAN>(주2)</SPAN>\n<SPAN>정정 후</SPAN>", "<SPAN>(주2)</SPAN><SPAN>정정 후</SPAN>"),
    ],
    ids=["account-label", "list-item", "inline-note"],
)
def test_cell_wraps_preserve_all_labels_and_values(
    quarterly_pair: Case, native: str, viewer: str
) -> None:
    xml = _page(native=True, after=native)
    _assert_corrected(_replay(quarterly_pair, xml, _page(native=False, after=viewer)))


@pytest.mark.parametrize(
    "native,viewer",
    [
        (INCOME, WRAPPED.replace("49,162,487", "49,162,488")),
        (INCOME, WRAPPED.replace("49,162,487", "49,16<BR/>2,487")),
        (INCOME, WRAPPED.replace("금융비용", "금융 비용")),
        (INCOME, WRAPPED.replace("금융비용", "금융수익")),
        ("<SPAN>49,16</SPAN>\n<SPAN>2,487</SPAN>", "<SPAN>49,16</SPAN><SPAN>2,487</SPAN>"),
        ("<SPAN>(주2)</SPAN> <SPAN>정정 후</SPAN>", "<SPAN>(주2)</SPAN><SPAN>정정 후</SPAN>"),
        # 피델릭스 20261112000218. A date and the following list number touch in XML.
        ("2026-09-114. 계약기간의 종료일", "2026-09-11<BR/>4. 계약기간의 종료일"),
    ],
    ids=[
        "one-won",
        "split-amount",
        "added-space",
        "changed-label",
        "split-xml-digits",
        "literal-xml-space",
        "date-then-number",
    ],
)
def test_no_digit_join_or_text_rewrite(quarterly_pair: Case, native: str, viewer: str) -> None:
    xml = _page(native=True, after=native)
    _assert_held(_replay(quarterly_pair, xml, _page(native=False, after=viewer)))


# 에프알텍 20261120000540, 주2 매출액. A flat change refers to a separate appendix.
SALES = """
<table>
<tr><th rowspan="2"></th><th colspan="2">제 27 기 3분기</th><th colspan="2">제 26 기 3분기</th></tr>
<tr><th>3개월</th><th>누적</th><th>3개월</th><th>누적</th></tr>
<tr><td>매출액</td><td>11,012,798,788</td><td>15,093,673,838</td>
<td>5,601,135,447</td><td>18,939,054,126</td></tr>
</table>
"""
# 삼지전자 20261215000282, 주2 heading, and 종근당 20261116002243, footnote.
HEADING = "<p>(주2)정정 후III. 재무에 관한 사항3. 연결재무제표 주석</p>"
NOTE = "<p>포함하였습니다.(*2) 당분기 중 신규 설립하였으며, 100% 지분을 보유하여</p>"


@pytest.mark.parametrize(
    "native,viewer",
    [
        (SALES, SALES),
        (
            HEADING + SALES,
            HEADING.replace("후III", "후<BR/>III").replace("항3", "항<BR/>3") + SALES,
        ),
        (SALES + NOTE, SALES + NOTE.replace(".(*2)", ".<BR/>(*2)")),
    ],
    ids=["merged-header", "heading-wrap", "footnote-wrap"],
)
def test_plain_change_rows_still_bind_the_appendix(
    quarterly_pair: Case, native: str, viewer: str
) -> None:
    xml = _page(native=True, appendix=native)
    _assert_corrected(_replay(quarterly_pair, xml, _page(native=False, appendix=viewer)))


@pytest.mark.parametrize(
    "viewer",
    [
        HEADING + SALES.replace("5,601,135,447", "5,601,135,448") + NOTE,
        HEADING + SALES.replace("누적", "3개월", 1) + NOTE,
        HEADING + SALES.replace("<th>누적</th>", "<td>누적</td>", 1) + NOTE,
        HEADING
        + SALES.replace('colspan="2">제 27', 'colspan="3">제 27').replace(
            ' colspan="2">제 26', ">제 26"
        )
        + NOTE,
        HEADING + SALES + NOTE.replace("100%", "90%"),
        HEADING + NOTE + SALES,
        HEADING + SALES,
    ],
    ids=["amount", "period", "header", "span", "percentage", "moved-note", "missing-note"],
)
def test_appendix_cell_text_structure_and_note_order_remain_evidence(
    quarterly_pair: Case, viewer: str
) -> None:
    xml = _page(native=True, appendix=HEADING + SALES + NOTE)
    _assert_held(_replay(quarterly_pair, xml, _page(native=False, appendix=viewer)))
