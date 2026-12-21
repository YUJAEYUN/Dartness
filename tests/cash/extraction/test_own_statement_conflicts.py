"""Synthetic competing rows inserted into the modified annual source layouts."""

import pytest

from dartness.cash.contract import CashValue
from tests.cash.extraction.test_own_statement_layouts import TALOS, inspect


@pytest.mark.parametrize(
    "label",
    [
        "연결 재무상태표",
        "가. 연결재무상태표",
        "연결 기준",
        "회사명 : 주식회사 유엑스엔",
        "제 20 (전) 기말",
        "2024년 12월 31일 현재",
        "전기말",
    ],
)
def test_competing_full_width_heading_in_amount_table_stays_held(label: str) -> None:
    row = f'<TR><TD COLSPAN="6">{label}</TD></TR>'
    changed = TALOS.replace("<TR><TD>현금", row + "<TR><TD>현금")
    result = inspect("20260323001652", "01020269", "(주)탈로스", changed)
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_font_only_and_regular_asset_name_do_not_imply_a_competing_period() -> None:
    # The font mark is also present on amounts in 20260323001580, XML line 18865.
    row = "<TR><TD>당기법인세자산</TD><TD></TD><TD>123</TD><TD></TD><TD>45</TD><TD></TD></TR>"
    changed = TALOS.replace("<TR><TD>현금", row + "<TR><TD>현금")
    changed = changed.replace("<TD>6,643", '<TD USERMARK="F-10 ">6,643')
    result = inspect("20260323001652", "01020269", "(주)탈로스", changed)
    assert isinstance(result.value, CashValue)
    assert result.value.amount_krw == 6_643_450_193
