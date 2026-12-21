"""Modified public DART annual statements for #274.

The IDs and comments point to the original XML and its cash row in III.4.
These development cases omit unrelated rows, formatting and the rest of the
filing. The amounts, comparative columns and labels come from the source.
"""

import re
from datetime import date
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.result import CashReportResult
from dartness.cash_report import inspect_cash_report
from dartness.disclosures.types import Disclosure
from tests.cash.extraction.test_own_balance_format import AS_OF, CHECKED, MINIMUM

# 20260629000311, line 4892. Title before the first table, numbered note suffix.
LUXPIA = """
<P>재 무 상 태 표</P>
<TABLE>
<TR><TD COLSPAN="2">제 26(당) 기 2025년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제 25(전) 기 2024년 12월 31일 현재</TD></TR>
<TR><TD>럭스피아 주식회사</TD><TD>(단위 : 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH><TH COLSPAN="2">제 26(당) 기</TH><TH COLSPAN="2">제 25(전) 기</TH></TR>
<TR><TD>현금및현금성자산(주석14,17)</TD>
<TD>2,239,428,201</TD><TD></TD><TD>670,772,464</TD><TD></TD></TR>
</TABLE>
""".strip()

# 20260323001181, line 6734. The caption occupies a table of its own.
UXN = """
<TABLE><TR><TD>재 무 상 태 표</TD></TR></TABLE>
<TABLE>
<TR><TD COLSPAN="2">제14(당)기말 2025년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제13(전)기말 2024년 12월 31일 현재</TD></TR>
<TR><TD>주식회사 유엑스엔</TD><TD>(단위 : 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH><TH>주석</TH>
<TH COLSPAN="2">제 14(당)기말</TH><TH COLSPAN="2">제 13(전)기말</TH></TR>
<TR><TD>현금및현금성자산</TD><TD>4,6</TD>
<TD>3,115,294,259</TD><TD></TD><TD>1,857,135,111</TD><TD></TD></TR>
</TABLE>
""".strip()

# 20260318000962, line 11392. A single cell names both issuer and unit.
ANGIOLAB = """
<P USERMARK="B">가. 재무상태표</P>
<TABLE>
<TR><TD>제 27 기 2025년 12월 31일 현재</TD></TR>
<TR><TD>제 26 기 2024년 12월 31일 현재</TD></TR>
<TR><TD>제 25 기 2023년 12월 31일 현재</TD></TR>
<TR><TD>주식회사 안지오랩         (단위 : 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH>
<TH COLSPAN="2">제 27 기</TH><TH COLSPAN="2">제 26 기</TH><TH COLSPAN="2">제 25 기</TH></TR>
<TR><TD>현금및현금성자산(주4,6,29)</TD><TD>196,440,940</TD><TD></TD>
<TD>710,475,408</TD><TD></TD><TD>54,463,168</TD><TD></TD></TR>
</TABLE>
""".strip()

# 20260323001652, line 4083. A first-row TD header, with a note column.
TALOS = """
<TABLE>
<TR><TD>재 무 상 태 표</TD></TR>
<TR><TD>제 21(당) 기 2025년 12월 31일 현재</TD></TR>
<TR><TD>제 20(전) 기 2024년 12월 31일 현재</TD></TR>
<TR><TD>주식회사 탈로스         (단위 : 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TD>과목</TD><TD>주석</TD>
<TD COLSPAN="2">제 21 (당)기말</TD><TD COLSPAN="2">제 20 (전)기말</TD></TR>
<TR><TD>현금및현금성자산</TD><TD>5,29,30</TD>
<TD>6,643,450,193</TD><TD></TD><TD>5,348,514,624</TD><TD></TD></TR>
</TABLE>
""".strip()

# 20260320000168, line 2994. An empty row before the issuer.
MIRACLE = """
<TABLE>
<TR><TD COLSPAN="2">재 무 상 태 표</TD></TR>
<TR><TD COLSPAN="2">제 12(당) 기말 2025년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제 11(전) 기말 2024년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2"></TD></TR>
<TR><TD>주식회사 한국미라클피플사</TD><TD>(단위: 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH><TH>주석</TH><TH>제 12(당) 기말</TH><TH>제 11(전) 기말</TH></TR>
<TR><TD>현금및현금성자산</TD><TD>6,29</TD><TD>971,423,161</TD><TD>632,197,393</TD></TR>
</TABLE>
""".strip()

# 20260731000744, line 5554. The first column is explicitly called 계정과목.
ITCEN = """
<TABLE>
<TR><TD COLSPAN="2">재 무 상 태 표</TD></TR>
<TR><TD COLSPAN="2">제22(당)기말 2025년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제21(전)기말 2024년 12월 31일 현재</TD></TR>
<TR><TD>주식회사 아이티센코어</TD><TD>(단위: 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>계정과목</TH><TH>주석</TH>
<TH COLSPAN="2">제 22(당)기</TH><TH COLSPAN="2">제 21(전)기</TH></TR>
<TR><TD>현금및현금성자산</TD><TD>4,5,6,7</TD>
<TD>3,003,861,754</TD><TD></TD><TD>2,037,106,376</TD><TD></TD></TR>
</TABLE>
""".strip()


def inspect(receipt: str, code: str, issuer: str, tables: str) -> CashReportResult:
    document = (
        '<DOCUMENT><DOCUMENT-NAME ACODE="11011">사업보고서</DOCUMENT-NAME>'
        f'<COMPANY-NAME AREGCIK="{code}">{issuer}</COMPANY-NAME><BODY><SECTION-1>'
        '<TITLE AASSOCNOTE="D-0-3-0-0">III. 재무에 관한 사항</TITLE><SECTION-2>'
        '<TITLE AASSOCNOTE="D-0-3-4-0">4. 재무제표</TITLE><P></P>\n'
        f"{tables}</SECTION-2></SECTION-1></BODY></DOCUMENT>"
    )
    payload = BytesIO()
    with ZipFile(payload, "w") as archive:
        archive.writestr(receipt + ".xml", document)
    filed = date.fromisoformat(receipt[:8])
    disclosure = Disclosure(receipt, code, issuer, "", "", "사업보고서", filed, issuer, "")
    return inspect_cash_report(
        disclosure, CashQuery(code, AS_OF), "standalone", MINIMUM, payload.getvalue(), CHECKED
    )


@pytest.mark.parametrize(
    "receipt,code,issuer,tables,amount",
    [
        ("20260629000311", "00578325", "럭스피아(주)", LUXPIA, "2,239,428,201"),
        ("20260323001181", "01396931", "주식회사 유엑스엔", UXN, "3,115,294,259"),
        ("20260318000962", "01115044", "주식회사 안지오랩", ANGIOLAB, "196,440,940"),
        ("20260323001652", "01020269", "(주)탈로스", TALOS, "6,643,450,193"),
        ("20260320000168", "01363924", "한국미라클피플사", MIRACLE, "971,423,161"),
        ("20260731000744", "00565215", "(주)아이티센코어", ITCEN, "3,003,861,754"),
    ],
    ids=["caption-note", "caption-table", "issuer-unit", "td", "spacer", "account"],
)
def test_own_statement_keeps_the_original_cell(
    receipt: str, code: str, issuer: str, tables: str, amount: str
) -> None:
    report = inspect(receipt, code, issuer, tables)
    assert report.status == "document_non_match", report.to_dict()["failure"]
    value = report.value
    assert isinstance(value, CashValue)
    assert value.as_of == AS_OF and value.basis == "standalone"
    assert value.amount_krw == int(amount.replace(",", ""))
    assert value.raw_amount.unit == "원"
    assert report.section is not None and report.section.text == tables
    assert report.section.sha256 == sha256(tables.encode()).hexdigest()
    position = re.search(r"chars\[(\d+):(\d+)\]", value.evidence.locator)
    assert position
    start, end = map(int, position.groups())
    assert tables[start:end] == f"<TD>{amount}</TD>"


@pytest.mark.parametrize(
    "original,changed",
    [
        ("재 무 상 태 표", "연결 재무상태표"),
        ("재 무 상 태 표", "요약 재무상태표"),
        ("<P>", "<P>단위 : 천원</P><P>"),
        ("<P>", "<P>재무상태표</P><P>"),
        ("</TABLE>\n<TABLE>", "</TABLE><P>단위 : 천원</P><TABLE>"),
        ("럭스피아 주식회사", "주식회사 유엑스엔"),
        ("(단위 : 원)", "(단위 : 원)(단위 : 천원)"),
        ("(주석14,17)", "(주석14,17) 등"),
        ("(주석14,17)", "(주석14,17 외)"),
        ("현금및현금성자산", "제한된 현금및현금성자산"),
        ("제 26(당) 기</TH>", "제 26(전) 기</TH>"),
        ("제 26(당) 기</TH>", "제 25(전) 기</TH>"),
        ("2025년", "2023년"),
        ("2,239,428,201</TD><TD>", "2,239,428,201</TD><TD>10"),
        ("<TD>2,239,428,201", '<TD ACONTEXT="PFY">2,239,428,201'),
    ],
)
def test_ambiguous_caption_or_cell_stays_held(original: str, changed: str) -> None:
    assert LUXPIA.count(original) == 1
    result = inspect(
        "20260629000311", "00578325", "럭스피아(주)", LUXPIA.replace(original, changed)
    )
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize(
    "original,changed",
    [
        ("주식회사 탈로스", "주식회사 유엑스엔"),
        ("주식회사 탈로스", ""),
        ("(단위 : 원)", "(단위 : 원)(단위 : 천원)"),
        ("(단위 : 원)", ""),
        ("(단위 : 원)", "(단위 : 달러)"),
        ("<TD>과목</TD>", "<TH>과목</TH>"),
        ("제 21 (당)기말", "제 21 (전)기말"),
        ("<TR><TD>현금", "<TR><TD></TD><TD></TD><TD>제20기</TD><TD>제21기</TD></TR><TR><TD>현금"),
    ],
)
def test_combined_issuer_and_td_headers_are_unambiguous(original: str, changed: str) -> None:
    assert TALOS.count(original) == 1
    result = inspect("20260323001652", "01020269", "(주)탈로스", TALOS.replace(original, changed))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize(
    "original,changed",
    [
        ("재 무 상 태 표", "연결재무상태표"),
        ("재 무 상 태 표", "재무상태표</TD><TD>단위:천원"),
        ("재 무 상 태 표", "재무상태표</TD></TR><TR><TD>연결 기준"),
        ("주식회사 유엑스엔", "럭스피아 주식회사"),
        ("제14(당)기말", "제14(전)기말"),
    ],
)
def test_title_table_must_only_contain_the_caption(original: str, changed: str) -> None:
    assert UXN.count(original) == 1
    result = inspect(
        "20260323001181", "01396931", "주식회사 유엑스엔", UXN.replace(original, changed)
    )
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None
