"""Modified quarterly notices. Only selected cells from the cited DART filings are used."""

from datetime import date

import pytest

from dartness.corrections.html import read_errata
from tests.corrections.test_errata_paragraphs import notice


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize(
    "first,corrected,submitted_on,corrected_on",
    [
        # 네오리진 20261113001485, 아톤 20261202000090, 세화피앤씨 20261204000505.
        ("2026-11-13", "2026년 11월 13일", date(2026, 11, 13), date(2026, 11, 13)),
        ("2026.11.13", "2026년 12월 2일", date(2026, 11, 13), date(2026, 12, 2)),
        ("2026년 11월 30일", "2026년 12월 4일", date(2026, 11, 30), date(2026, 12, 4)),
    ],
    ids=["iso-first", "december-2", "december-4"],
)
def test_explicit_dates_remain_distinct(
    native: bool, first: str, corrected: str, submitted_on: date, corrected_on: date
) -> None:
    page = notice("오기정정", native=native).decode()
    page = page.replace("2026년 11월 13일", "{first}").replace("2026년 11월 30일", corrected)
    page = page.replace("{first}", first)
    observed = read_errata(page.encode(), native=native)
    assert (observed.first_submitted_on, observed.corrected_on) == (submitted_on, corrected_on)


@pytest.mark.parametrize(
    "first",
    [
        "20026-11-20",  # 아이지넷 20261216000217. Do not repair the five-digit year.
        "2026-1-13",
        "2026-11.13",
        "2026-11-13 예정",
        "2026년 11월 1 3일",
    ],
    ids=["year-typo", "short-iso", "mixed", "suffix", "split-digit"],
)
def test_unconfirmed_first_submission_is_never_inferred_from_the_correction(first: str) -> None:
    page = notice("오기정정").replace("2026년 11월 13일".encode(), first.encode())
    with pytest.raises(ValueError, match="explicit_errata_date_required"):
        read_errata(page)


# 티에스아이 20261215000162, 주2 매출실적. Retain the 15-row product label and
# the five groups of three rows. Omit the two prior periods and the final totals.
SALES = """
<table>
<tr><th>매출유형</th><th colspan="2">품 목</th><th>2026년(제16기 3분기)</th></tr>
<tr><td rowspan="15">제 품</td><td rowspan="3">믹싱시스템매출</td>
<td>수 출</td><td>210,470</td></tr>
<tr><td>내 수</td><td>8,328</td></tr>
<tr><td>소 계</td><td>218,798</td></tr>
<tr><td rowspan="3">제작품매출</td><td>수 출</td><td>4,751</td></tr>
<tr><td>내 수</td><td>3,600</td></tr>
<tr><td>소 계</td><td>8,351</td></tr>
<tr><td rowspan="3">공사매출</td><td>수 출</td><td>26,218</td></tr>
<tr><td>내 수</td><td>3,786</td></tr>
<tr><td>소 계</td><td>30,004</td></tr>
<tr><td rowspan="3">소재매출</td><td>수 출</td><td>-</td></tr>
<tr><td>내 수</td><td>68</td></tr>
<tr><td>소 계</td><td>68</td></tr>
<tr><td rowspan="3">기타</td><td>수 출</td><td>8,183</td></tr>
<tr><td>내 수</td><td>711</td></tr>
<tr><td>소 계</td><td>8,894</td></tr>
</table>
"""


def test_product_header_covers_only_the_fifteen_rows_that_follow_it() -> None:
    observed = read_errata(notice("기재정정") + SALES.encode())
    assert observed.details is not None
    (table,) = observed.details.appendix
    assert not isinstance(table, str)
    header, *rows = table.rows
    assert [cell.colspan for cell in header] == [1, 2, 1]
    assert len(rows) == 15 and rows[0][0].rowspan == 15
    assert [len(row) for row in rows] == [4, 2, 2] + [3, 2, 2] * 4


@pytest.mark.parametrize("span", ["14", "16"])
def test_an_unfilled_or_overrunning_product_header_stays_ambiguous(span: str) -> None:
    broken = SALES.replace('rowspan="15"', f'rowspan="{span}"')
    with pytest.raises(ValueError, match="merged_errata_cell|incomplete_errata_changes"):
        read_errata(notice("기재정정") + broken.encode())
