"""Modified annual DART examples. Only the relevant rows of III.4 are retained."""

import pytest

from dartness.cash.contract import CashValue
from tests.cash.extraction.test_own_statement_layouts import inspect

# 20260309001126, line 4647. The paragraph consists only of a styled caption.
COSET = """
<P>
<SPAN USERMARK="F-GL11 B">재무상태표</SPAN>
</P>
<TABLE>
<TR><TD COLSPAN="2">제27(당)기 2025년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제26(전)기 2024년 12월 31일 현재</TD></TR>
<TR><TD COLSPAN="2">제25(전전)기 2023년 12월 31일 현재</TD></TR>
<TR><TD>회사명 : 주식회사 코셋</TD><TD>(단위 : 원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH>
<TH COLSPAN="2">제27(당)기</TH><TH COLSPAN="2">제26(전)기</TH><TH COLSPAN="2">제25(전전)기</TH></TR>
<TR><TD>1. 현금및현금성자산(주석4,8,12)</TD><TD>276,001,723</TD><TD></TD>
<TD>366,120,789</TD><TD></TD><TD>1,003,840,625</TD><TD></TD></TR>
</TABLE>
""".strip()

# 20260324001035, line 6867. The same font markup appears in the label and all three amounts.
MEDIZEN = """
<TABLE>
<TR><TD>재무상태표</TD></TR>
<TR><TD>제 14 기 2025년 12월 31일 현재</TD></TR>
<TR><TD>제 13 기 2024년 12월 31일 현재</TD></TR>
<TR><TD>제 12 기 2023년 12월 31일 현재</TD></TR>
<TR><TD>주식회사 메디젠휴먼케어      (단위:원)</TD></TR>
</TABLE>
<TABLE>
<TR><TD>구분</TD><TD>제14기</TD><TD>제13기</TD><TD>제12기</TD></TR>
<TR><TD USERMARK="F-BT10 "><P USERMARK="F-BT10 ">현금및현금성자산</P></TD>
<TD USERMARK="F-BT10 ">177,740,815</TD><TD USERMARK="F-BT10 ">446,664,173</TD>
<TD USERMARK="F-BT10 ">482,554,533</TD></TR>
</TABLE>
""".strip()


def test_styled_caption_preserves_title_and_value() -> None:
    result = inspect("20260309001126", "00965062", "(주)코셋", COSET)
    assert result.section is not None and result.section.text == COSET
    assert isinstance(result.value, CashValue)
    assert result.value.amount_krw == 276_001_723
    assert result.value.raw_amount.unit == "원"


def test_plain_amount_with_font_mark() -> None:
    result = inspect("20260324001035", "01023822", "메디젠휴먼케어", MEDIZEN)
    assert result.section is not None and result.section.text == MEDIZEN
    assert isinstance(result.value, CashValue)
    assert result.value.amount_krw == 177_740_815
    assert result.value.raw_amount.unit == "원"


@pytest.mark.parametrize("extra", ["연결", "요약", "(단위:천원)", "<SPAN>연결</SPAN>"])
def test_extra_caption_text_is_not_typography(extra: str) -> None:
    changed = COSET.replace("<P>", "<P>" + extra)
    result = inspect("20260309001126", "00965062", "(주)코셋", changed)
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize(
    "attributes",
    ['USERMARK="F-BT10 " ANEGATED="Y"', 'ACONTEXT="PFY"', 'USERMARK="F-BT10 PFY"'],
)
def test_extra_cell_attributes_cannot_be_ignored(attributes: str) -> None:
    changed = MEDIZEN.replace('USERMARK="F-BT10 ">177', attributes + ">177")
    assert changed != MEDIZEN
    result = inspect("20260324001035", "01023822", "메디젠휴먼케어", changed)
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None
