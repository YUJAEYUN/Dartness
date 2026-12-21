"""Synthetic variants of untagged annual statements. CASH-001, CASH-003, AMOUNT-001."""

from datetime import date
from decimal import Decimal

import pytest

from dartness.cash.extraction.own_flow import verify_own_flow

_CAPTION = '<TR><TD COLSPAN="2">현 금 흐 름 표</TD></TR>'
_ROW = "<TR><TD>Ⅵ. 기말의 현금</TD><TD></TD><TD>1,234</TD><TD></TD><TD>9,876</TD></TR>"
_FLOW = f"""<TABLE>
{_CAPTION}
<TR><TD COLSPAN="2">제 8(당)기 2025년 1월 1일부터 2025년 12월 31일까지</TD></TR>
<TR><TD COLSPAN="2">제 7(전)기 2024년 1월 1일부터 2024년 12월 31일까지</TD></TR>
<TR><TD>회사명 : 주식회사 가람</TD><TD>(단위 : 천원)</TD></TR>
</TABLE>
<TABLE>
<TR><TH>과목</TH><TH COLSPAN="2">제8기</TH><TH COLSPAN="2">제7기</TH></TR>
<TR><TD>Ⅴ. 기초의 현금</TD><TD></TD><TD>9,876</TD><TD></TD><TD>100</TD></TR>
{_ROW}
</TABLE>"""
_DOCUMENT = f"""<DOCUMENT>
<DOCUMENT-NAME ACODE="11011">사업보고서</DOCUMENT-NAME>
<COMPANY-NAME AREGCIK="12345678">가람(주)</COMPANY-NAME>
<BODY><COVER><P>(제 8 기)</P>
<TU AUNIT="PERIODFROM" AUNITVALUE="20250101">2025년 01월 01일</TU>
<TU AUNIT="PERIODTO" AUNITVALUE="20251231">2025년 12월 31일</TU></COVER>
<SECTION-1><TITLE AASSOCNOTE="D-0-3-0-0">III. 재무에 관한 사항</TITLE>
<SECTION-2><TITLE AASSOCNOTE="D-0-3-4-0">4. 재무제표</TITLE>
<TABLE><TR><TD>재무상태표</TD></TR></TABLE>
<TABLE><TR><TD>현금및현금성자산</TD><TD>1,234</TD></TR></TABLE>
{_FLOW}
</SECTION-2></SECTION-1></BODY></DOCUMENT>"""


def _verify(document: str, amount: int = 1_234_000) -> dict[str, object]:
    return verify_own_flow(
        document.encode(),
        corp_code="12345678",
        start=date(2025, 1, 1),
        end=date(2025, 12, 31),
        amount=Decimal(amount),
    )


def test_verify_current_closing_cell() -> None:
    result = _verify(_DOCUMENT)
    assert result["amount_krw"] == "1234000"
    assert result["raw_amount"] == "1,234"
    assert result["unit"] == "천원"
    line = _DOCUMENT.splitlines().index(_ROW) + 1
    assert f"line {line}" in str(result["locator"])
    assert "현금흐름표" in str(result["locator"])


def test_external_caption_and_explicit_cash_label() -> None:
    source = _DOCUMENT.replace(_CAPTION, "").replace(
        _FLOW.splitlines()[0] + "\n\n", "<P>라. 현금흐름표</P><TABLE>\n"
    )
    source = source.replace("Ⅵ. 기말의 현금", "VI. 기말 현금및현금성자산(주4)")
    assert _verify(source)["amount_krw"] == "1234000"


@pytest.mark.parametrize(
    ("original", "changed"),
    [
        ("12345678", "87654321"),
        ("회사명 : 주식회사 가람", "주식회사 다름"),
        ("4. 재무제표", "4. 연결재무제표"),
        ("III. 재무에 관한 사항", "III. 재무제표 주석"),
        ("D-0-3-4-0", "D-0-3-2-0"),
        ("현 금 흐 름 표", "연결 현금흐름표"),
        ("(제 8 기)", "(제 9 기)"),
        ("2025년 1월 1일부터", "2025년 2월 1일부터"),
        ("2025년 12월 31일까지", "2025년 12월 30일까지"),
        ("제 7(전)기", "제 8(전)기"),
        ("제8기", "제7기"),
        ("제8기", "제8(전)기"),
        ("제8기", "제9기"),
        ("(단위 : 천원)", "(단위 : USD)"),
        ("(단위 : 천원)", ""),
        ("기말의 현금", "기초의 현금"),
        ("기말의 현금", "제한된 기말의 현금"),
        ("기말의 현금", "기말의 현금및예치금"),
        (_ROW, _ROW + _ROW),
        (_FLOW, _FLOW + _FLOW),
        (_ROW, _ROW.replace("<TD></TD>", "<TD>255</TD>")),
        (_ROW, _ROW.replace("1,234", "-")),
        (_ROW, _ROW.replace("<TD>1,234", '<TD ACONTEXT="PFY">1,234')),
        (_ROW, _ROW.replace("1,234", "1,235")),
        ("20250101", "20250102"),
    ],
)
def test_ambiguous_or_inconsistent_evidence(original: str, changed: str) -> None:
    assert original in _DOCUMENT
    with pytest.raises(ValueError):
        _verify(_DOCUMENT.replace(original, changed))


def test_never_select_the_column_by_amount() -> None:
    with pytest.raises(ValueError, match="own_flow_amount_mismatch"):
        _verify(_DOCUMENT, 9_876_000)


@pytest.mark.parametrize("caption", ["<P>연결</P>", "<P>(단위 : USD)</P>", "<P>요약</P>"])
def test_conflicting_caption_before_context(caption: str) -> None:
    with pytest.raises(ValueError):
        _verify(_DOCUMENT.replace(_FLOW, caption + _FLOW))


def test_cover_term_must_be_visible() -> None:
    with pytest.raises(ValueError):
        _verify(_DOCUMENT.replace("<P>(제 8 기)</P>", '<P USERMARK="(제 8 기)"></P>'))


def test_reordered_terms_still_select_the_declared_year() -> None:
    swapped = _DOCUMENT.replace(
        '<TH COLSPAN="2">제8기</TH><TH COLSPAN="2">제7기</TH>',
        '<TH COLSPAN="2">제7기</TH><TH COLSPAN="2">제8기</TH>',
    )
    assert _verify(swapped, 9_876_000)["raw_amount"] == "9,876"
    with pytest.raises(ValueError, match="own_flow_amount_mismatch"):
        _verify(swapped)


def test_single_column_under_each_prior_and_current_header() -> None:
    source = _DOCUMENT.replace(
        _ROW, "<TR><TD>ⅥI. 기말의 현금</TD><TD>1,234</TD><TD>9,876</TD></TR>"
    )
    source = source.replace('<TH COLSPAN="2">', "<TH>")
    source = source.replace("<TD></TD><TD>9,876</TD><TD></TD>", "<TD>9,876</TD>")
    assert _verify(source)["amount_krw"] == "1234000"


def test_visible_cover_term_in_span() -> None:
    source = _DOCUMENT.replace("(제 8 기)", '<SPAN USERMARK="F-GL ">(제 8 기)</SPAN>')
    assert _verify(source)["amount_krw"] == "1234000"


def test_duplicate_cover_terms() -> None:
    source = _DOCUMENT.replace("<P>(제 8 기)</P>", "<P>(제 8 기)</P><SPAN>(제 7 기)</SPAN>")
    with pytest.raises(ValueError, match="own_flow_cover_mismatch"):
        _verify(source)


def test_invalid_colspan_in_context() -> None:
    source = _DOCUMENT.replace('COLSPAN="2">제 7(전)기', 'COLSPAN="3">제 7(전)기')
    with pytest.raises(ValueError, match="incomplete_own_flow_context"):
        _verify(source)


def test_empty_spacing_row_preserves_the_next_period() -> None:
    spacing = '<TR><TD COLSPAN="2">　</TD></TR>'
    source = _DOCUMENT.replace(_CAPTION, _CAPTION + spacing)
    assert _verify(source)["amount_krw"] == "1234000"
    with pytest.raises(ValueError):
        _verify(source.replace(spacing, '<TR><TD COLSPAN="2">제9기</TD></TR>'))


def test_negative_and_nonfinite_balance_values_are_invalid() -> None:
    for amount in (Decimal("-1"), Decimal("NaN"), Decimal("sNaN")):
        with pytest.raises(ValueError, match="invalid_own_flow_input"):
            verify_own_flow(
                _DOCUMENT.encode(),
                corp_code="12345678",
                start=date(2025, 1, 1),
                end=date(2025, 12, 31),
                amount=amount,
            )
