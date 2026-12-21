"""Synthetic flat notices using the web-only wrap in Hanwha's 20261130001517 reason."""

import pytest

from dartness.corrections.html import read_errata

REASON = "2026년 3분기 지급여력비율(K-ICS)산출 완료에 따른 정정 기재"
WRAPPED = "2026년 3분기 지급여력비율(K-ICS)<BR/>산출 완료에 따른 정정 기재"


def notice(reason: str, *, native: bool = False) -> bytes:
    heading = (
        "<TITLE>정정신고(보고)</TITLE>" if native else '<p class="correction">정정신고(보고)</p>'
    )
    return f"""
    {heading}
    <table>
    <tr><td>2026년 11월 30일</td></tr>
    <tr><td>1. 정정대상 공시서류 :</td><td>분기보고서</td></tr>
    <tr><td>2. 정정대상 공시서류의 최초제출일 :</td><td>2026년 11월 13일</td></tr>
    </table>
    <table>
    <tr><th>항목</th><th>정정요구ㆍ명령관련여부</th><th>정정사유</th>
    <th>정정전</th><th>정정후</th></tr>
    <tr><td>비율</td><td>아니오</td><td>{reason}</td><td>1</td><td>123</td></tr>
    </table>
    """.encode()


def test_default_preserves_literal_web_observation() -> None:
    assert read_errata(notice(WRAPPED)).changes[0][2] == REASON.replace(")산출", ") 산출")


def test_opt_in_can_recover_native_text_from_web_wrap() -> None:
    native = read_errata(notice(REASON, native=True), native=True)
    web = read_errata(notice(WRAPPED), join_wrapped_text=True)
    assert web.changes == native.changes == (("비율", "아니오", REASON, "1", "123"),)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("1<BR/>23", "1 23"),
        ("1 23", "1 23"),
        ("123", "123"),
        ("산출 <BR/>완료", "산출 완료"),
        ("산출<BR/> 완료", "산출 완료"),
        ("산출 완료", "산출 완료"),
    ],
)
def test_joining_wraps_cannot_erase_existing_boundaries(source: str, expected: str) -> None:
    assert read_errata(notice(source), join_wrapped_text=True).changes[0][2] == expected


@pytest.mark.parametrize(
    ("reason", "error"),
    [
        ("<table></table>", "nested_errata_table"),
        ('사유</td><td colspan="2">다른 칸', "merged_errata_cell"),
    ],
)
def test_joining_wraps_preserves_table_boundaries(reason: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        read_errata(notice(reason), join_wrapped_text=True)
