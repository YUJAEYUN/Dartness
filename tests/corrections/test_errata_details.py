"""Reduced, modified quarterly notices from the public DART correction sections.

20261116001406 (국일신동) shows the two current and prior operating income cells.
20261120000227 (동일금속) has paired two-level headers inside the changed cells.
20261119000332 (푸드웰) shares the flag and reason over two changes, then gives
the amounts in separate tables. Only selected cells and spans are reproduced.
"""

import pytest

from dartness.cash.corrections.binding import _check_errata_agreement
from dartness.corrections.html import read_errata
from tests.corrections.test_errata_paragraphs import notice

BEFORE = (
    "<table><tr><td>영업이익(손실)</td><td>1,376,505,183</td><td>1,321,596,796</td></tr></table>"
)
AFTER = "<table><tr><td>영업이익(손실)</td><td>567,401,948</td><td>(209,964,265)</td></tr></table>"
INCOME = f"<td>{BEFORE}</td><td>{AFTER}</td>"
DETAIL = """
<table>
<tr><th rowspan="2"></th><th colspan="2">제 60 기 3분기</th></tr>
<tr><th>3개월</th><th>누적</th></tr>
<tr><td>매출액</td><td>93,443,691,542</td><td>272,734,007,763</td></tr>
</table>
"""
SHARED = """
<td rowspan="2">부</td><td rowspan="2">기재 오류 정정</td>
<td>주1)정정전</td><td>주2)정정후</td></tr>
<tr><td>주당이익</td><td>주3)정정전</td><td>주4)정정후</td>
"""


def _page(values: str, *, native: bool = False, appendix: str = "") -> bytes:
    template = notice("기재정정", native=native).decode()
    if values.lstrip().startswith("<td rowspan"):
        source = "<td>아니오</td><td>기재정정</td><td>1</td><td>123</td>"
    else:
        source = "<td>1</td><td>123</td>"
    assert template.count(source) == 1
    return (template.replace(source, values) + appendix).encode()


def _compare(native: bytes, web: bytes) -> None:
    _check_errata_agreement(read_errata(native, native=True), read_errata(web), (), True, web)


def test_operating_income_stays_in_its_original_column() -> None:
    web = _page(INCOME)
    _compare(_page(INCOME, native=True), web)
    (change,) = read_errata(web).changes
    assert len(change) == 5
    assert "1,376,505,183" in change[3] and "1,321,596,796" in change[3]
    assert "567,401,948" in change[4] and "(209,964,265)" in change[4]
    assert "567,401,948" not in change[3]


@pytest.mark.parametrize(
    "left,right",
    [
        (INCOME, INCOME.replace("567,401,948", "567,401,949")),
        (INCOME, INCOME.replace("567,401,948", "56<BR/>7,401,948")),
        (INCOME, INCOME.replace("<td>567", '<td colspan="2">567')),
        (INCOME, INCOME.replace("1,376,505,183", "1,376,505,182")),
        (
            "<td>전</td><td>" + AFTER + "</td>",
            "<td>전</td><td>영업이익(손실)567,401,948(209,964,265)</td>",
        ),
        ("<td>전</td><td>주1)" + AFTER + "</td>", "<td>전</td><td>" + AFTER + "주1)</td>"),
        (
            "<td>전</td><td>" + BEFORE + AFTER + "</td>",
            "<td>전</td><td>" + (BEFORE + AFTER).replace("</table><table>", "") + "</td>",
        ),
        (
            "<td>전</td><td><table><tr><td>1</td><td>23</td></tr></table></td>",
            "<td>전</td><td><table><tr><td>12</td><td>3</td></tr></table></td>",
        ),
        (
            "<td>전</td><td>" + DETAIL + "</td>",
            "<td>전</td><td>" + DETAIL.replace("<th>누적</th>", "<td>누적</td>") + "</td>",
        ),
    ],
)
def test_outer_text_and_each_nested_boundary_must_agree(left: str, right: str) -> None:
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(_page(left, native=True), _page(right))


def test_nested_merged_headers_are_distinct_from_outer_change_columns() -> None:
    values = f"<td>{BEFORE}</td><td>단위 원{DETAIL}주1)</td>"
    web = _page(values).replace("기재정정".encode(), "기재<BR/>정정".encode())
    _compare(_page(values, native=True), web)
    (change,) = read_errata(web).changes
    assert all(
        label in change[4] for label in ("단위 원", "3개월", "누적", "93,443,691,542", "주1)")
    )


def test_explicitly_shared_flag_and_reason_do_not_shift_either_pair() -> None:
    native = _page(SHARED, native=True, appendix="주1)정정전" + DETAIL)
    web = _page(SHARED, appendix="주1)정정전" + DETAIL)
    _compare(native, web)
    first, second = read_errata(web).changes
    assert first[1:] == ("부", "기재 오류 정정", "주1)정정전", "주2)정정후")
    assert second[0] == "주당이익" and second[-2:] == ("주3)정정전", "주4)정정후")
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(native, _page(SHARED, appendix="주9)정정전" + DETAIL))
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(native, web.replace(b"93,443,691,542", b"93,443,691,543"))


@pytest.mark.parametrize(
    "values",
    [
        SHARED.replace('rowspan="2"', 'rowspan="3"', 1),
        SHARED.replace('rowspan="2"', 'rowspan="1"', 1),
        SHARED.replace("주3)정정전", "주3)정정전</td><td>중복"),
        "<td>전</td><td>" + DETAIL.replace("<td>93", '<td colspan="2">93') + "</td>",
        f"<td>전</td><td>{DETAIL.replace('rowspan=', 'rowspan="2" rowspan=')}</td>",
        f"<td>전</td><td>{DETAIL.replace('rowspan="2"', 'rowspan="9"')}</td>",
        f"<td>전</td><td>{DETAIL.replace('colspan="2"', 'colspan="0"')}</td>",
        f"<td>전</td><td>{DETAIL.replace('colspan="2"', 'colspan="9999999999"')}</td>",
    ],
)
def test_unresolved_spans_never_supply_missing_cells(values: str) -> None:
    with pytest.raises(ValueError, match="merged_errata_cell|incomplete_errata_changes"):
        read_errata(_page(values))


@pytest.mark.parametrize("detail", ["<table></table>", f"<table><tr><td>{AFTER}</td></tr></table>"])
def test_empty_or_deeper_tables_are_unsupported(detail: str) -> None:
    with pytest.raises(ValueError, match="nested_errata_table"):
        read_errata(_page(f"<td>전</td><td>{detail}</td>"))


def test_nested_tables_are_limited_to_quarterly_before_and_after_cells() -> None:
    with pytest.raises(ValueError, match="nested_errata_table"):
        read_errata(notice(AFTER))
    with pytest.raises(ValueError, match="nested_errata_table"):
        read_errata(_page(INCOME).replace("분기보고서".encode(), "사업보고서".encode()))


@pytest.mark.parametrize(
    "native, web",
    [
        ("지급여력비율(K-ICS)", "지급여력비율<BR/>(K-ICS)"),
        ("×100주2) 연결", "×100<BR/>주2) 연결"),
        ("일치합니다.주4)정정후", "일치합니다.<BR/><BR/>주4)정정후"),
    ],
)
def test_viewer_wraps_in_abbreviations_and_footnotes(native: str, web: str) -> None:
    # Modified 20261130000485 and 20261119000332, retaining the observed break positions.
    values = f"<td>{BEFORE}</td><td>{AFTER}{native}</td>"
    _compare(_page(values, native=True), _page(values.replace(native, web)))


@pytest.mark.parametrize(
    "web",
    ["×100 <BR/>주2)", "×100<BR/> 주2)", "×10<BR/>0주2)", "×100<BR/>주3)", "×100<BR/>주2)원"],
)
def test_footnote_wraps_cannot_change_source_spaces_numbers_or_units(web: str) -> None:
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(notice("×100주2)", native=True), notice(web))


def test_single_blank_separator_stays_between_its_two_tables() -> None:
    # Modified 20261117000120 (코오롱글로벌) places a one-cell spacer between two periods.
    gap = "<table><tr><td></td></tr></table>"
    left = f"<td>전</td><td>{BEFORE}{gap}{AFTER}</td>"
    native = _page(left, native=True)
    _compare(native, _page(left.replace("<td></td>", "<td><BR/></td>")))
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(native, _page(left.replace(gap, "")))
    with pytest.raises(ValueError, match="nested_errata_table"):
        read_errata(_page(f"<td>전</td><td>{gap}</td>"))


@pytest.mark.parametrize(
    "ambiguous",
    [
        "<tr><td>2026.11.30</td></tr>",
        "<tr><td>2. 정정대상 공시서류의 최초제출일 :</td><td>2026.11.01</td></tr>",
    ],
)
def test_nested_fields_cannot_duplicate_top_level_metadata(ambiguous: str) -> None:
    with pytest.raises(ValueError, match="nested_errata_table"):
        read_errata(_page(f"<td>전</td><td><table>{ambiguous}</table></td>"))


def test_visible_delimiters_do_not_count_as_nested_content() -> None:
    empty = "<table><tr><td></td><td></td></tr></table>"
    with pytest.raises(ValueError, match="nested_errata_table"):
        read_errata(_page(f"<td>전</td><td>{empty}</td>"))


def test_shared_rows_preserve_physical_spans_and_note_boundaries() -> None:
    observed = read_errata(_page(SHARED, appendix="주1)정정전" + DETAIL))
    assert observed.details is not None
    header, first, second = observed.details.changes.rows
    assert len(header) == len(first) == 5 and len(second) == 3
    assert [cell.rowspan for cell in first] == [1, 2, 2, 1, 1]
    assert observed.details.appendix[0] == "주1)정정전"


def test_appendix_keeps_the_blank_separator_between_periods() -> None:
    # 20261117000120 (코오롱글로벌) places these tables after the change rows.
    current = "<table><tr><td>기초금액</td><td>351,451</td></tr></table>"
    gap = "<table><tr><td></td></tr></table>"
    prior = "<table><tr><td>전기말</td><td>(단위 : 백만원)</td></tr></table>"
    native = _page(INCOME, native=True, appendix=current + gap + prior)
    web = _page(INCOME, appendix=current + gap.replace("<td>", "<td><BR/>") + prior)
    _compare(native, web)
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(native, _page(INCOME, appendix=current + prior))
    with pytest.raises(ValueError, match="incomplete_errata_changes|nested_errata_table"):
        read_errata(_page(INCOME, appendix=gap + current + prior))
