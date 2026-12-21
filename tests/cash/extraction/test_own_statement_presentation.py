"""Synthetic annual documents using presentation variants seen in public DART filings."""

import pytest

from dartness.disclosures.own_balance import find_own_balance_section

ISSUER = "주식회사 프로젠"
HEADING = "<P>가. 재무상태표</P>"
SPACER = '<P USERMARK="F-GL "></P>'


def statement(lead: str, company_cell: str) -> tuple[str, str]:
    tables = (
        "<TABLE><TR><TD>재 무 상 태 표</TD></TR>"
        "<TR><TD>제 28 기 2025년 12월 31일 현재</TD></TR>"
        f"<TR><TD>{company_cell}</TD><TD>(단위 : 원)</TD></TR></TABLE>"
        "<TABLE><TR><TH>과목</TH><TH>제 28 기</TH></TR>"
        "<TR><TD>현금및현금성자산</TD><TD>515,417,398</TD></TR></TABLE>"
    )
    document = (
        f"<DOCUMENT><COMPANY-NAME>{ISSUER}</COMPANY-NAME><BODY><SECTION-1>"
        '<TITLE AASSOCNOTE="D-0-3-0-0">III. 재무에 관한 사항</TITLE><SECTION-2>'
        '<TITLE AASSOCNOTE="D-0-3-4-0">4. 재무제표</TITLE>'
        f"{lead}\n{tables}</SECTION-2></SECTION-1></BODY></DOCUMENT>"
    )
    return document, tables


@pytest.mark.parametrize(
    ("lead", "company_cell"),
    [
        pytest.param("<P></P>", "회사명 : 프로젠 주식회사", id="label-20260323001549"),
        pytest.param("", "회사명 : 주식회사 프로젠", id="label-20260617000188"),
        pytest.param("<P></P>\n" + HEADING, ISSUER, id="heading-20260318000161"),
        pytest.param(SPACER, ISSUER, id="blank-paragraph-20260319000105"),
    ],
)
def test_formatting_preserves_both_original_tables(lead: str, company_cell: str) -> None:
    # IDs identify the layout alone. These are not cash expectations for those filings.
    document, expected = statement(lead, company_cell)
    assert find_own_balance_section(document).text == expected


@pytest.mark.parametrize(
    ("lead", "company_cell"),
    [
        ("", "자회사명 : 주식회사 프로젠"),
        ("", "회사명 : 주식회사 판도라티비"),
        ("", "회사명 : 회사명 : 주식회사 프로젠"),
        ("<P>가. 연결재무상태표</P>", ISSUER),
        ('<P USERMARK="F-GL ">연결 기준</P>', ISSUER),
        (HEADING + "<P>단위 : 천원</P>", ISSUER),
        ("<P>요약 재무제표</P>" + HEADING, ISSUER),
    ],
)
def test_conflicting_context_still_blocks_selection(lead: str, company_cell: str) -> None:
    document, _ = statement(lead, company_cell)
    with pytest.raises(ValueError, match="missing_or_ambiguous_balance_group"):
        find_own_balance_section(document)
