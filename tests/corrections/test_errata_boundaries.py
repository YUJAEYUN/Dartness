"""Synthetic numeric splits and a credit-rating wrap from 20261130001683."""

import pytest

from dartness.corrections.html import read_errata
from tests.corrections.test_errata_details import _compare
from tests.corrections.test_errata_paragraphs import notice


def test_second_date_with_split_digits_is_not_a_reason_to_pick_the_first() -> None:
    viewer = notice("정정").decode()
    extra = "<tr><td>2026년 11월 1<BR/>2일</td></tr>"
    with pytest.raises(ValueError, match="missing_or_ambiguous_errata_fields"):
        read_errata(viewer.replace("</tr>", "</tr>" + extra, 1).encode())


@pytest.mark.parametrize(
    ("number", "viewer"),
    [
        ("123", "<p>1</p><p>23</p>"),
        ("1,234", "<p>1,</p><p>234</p>"),
        ("-123", "<p>-</p><p>123</p>"),
        ("(123)", "(<p>123</p>)"),
    ],
)
def test_separate_paragraphs_do_not_make_one_number(number: str, viewer: str) -> None:
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(notice(number, native=True), notice(viewer))


def test_credit_rating_with_korean_comment_is_not_a_split_negative_amount() -> None:
    _compare(notice("A-(부정적)", native=True), notice("A-<BR/>(부정적)"))
