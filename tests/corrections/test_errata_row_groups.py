"""Selected DART correction rows in a synthetic quarterly notice, with deliberate edits."""

import pytest

from dartness.corrections.html import read_errata
from tests.corrections.test_errata_details import _compare
from tests.corrections.test_errata_paragraphs import notice


def _rows(rows: str, *, native: bool = False) -> bytes:
    page = notice("오기", native=native).decode()
    start = page.index("<tr><td>비율</td>")
    return (page[:start] + rows + page[page.index("</tr>", start) + len("</tr>") :]).encode()


# 케일럼 20261203000421, all five pairs in the original order.
REASON = "XBRL편집오류에 따른 계정과목 위치착오 및 오기"
SHARED_REASON = f"""
<tr><td>Ⅲ.1. 나.요약별도재무정보</td><td>부</td><td rowspan="5">{REASON}</td>
<td>(주1)</td><td>(주2)</td></tr>
<tr><td>Ⅲ.2. 2-1.연결재무상태표</td><td>부</td><td>(주3)</td><td>(주4)</td></tr>
<tr><td>Ⅲ.2. 2-3.연결자본변동표</td><td>부</td><td>(주5)</td><td>(주6)</td></tr>
<tr><td>Ⅲ.4. 4-1.재무상태표</td><td>부</td><td>(주7)</td><td>(주8)</td></tr>
<tr><td>Ⅲ.4. 4-3.자본변동표</td><td>부</td><td>(주9)</td><td>(주10)</td></tr>
"""

# 엠에스바이오 20261117000004, first two rows and the later independent cash row.
EARNINGS = """
<tr><td rowspan="2">III. 재무에 관한 사항1.요약재무정보</td>
<td rowspan="2">부</td><td rowspan="2">주당이익 기재오류</td>
<td>기본주당이익72</td><td>기본주당이익159</td></tr>
<tr><td>희석 주당이익155</td><td>희석 주당이익158</td></tr>
"""
CASH = """
<tr><td>III. 재무에 관한 사항4.재무제표4-4. 현금흐름표</td><td>부</td>
<td>기말의 현금</td><td>4,018,040,106</td><td>5,906,892,107</td></tr>
"""
# 오늘이엔엠 20261116002088, the first two headings before the five-column changes.
HEADINGS = """
<tr><td colspan="5">III. 재무에 관한 사항</td></tr>
<tr><td colspan="5">1. 요약재무정보</td></tr>
"""


def test_one_reason_does_not_merge_the_individual_flags_or_note_references() -> None:
    viewer = _rows(SHARED_REASON.replace("2-1.연결", "2-1.<BR/>연결"))
    _compare(_rows(SHARED_REASON, native=True), viewer)
    observed = read_errata(viewer)
    assert observed.details is not None
    header, first, *rest = observed.details.changes.rows
    assert len(header) == 5 and [cell.rowspan for cell in first] == [1, 1, 5, 1, 1]
    assert [len(row) for row in rest] == [4, 4, 4, 4]
    assert observed.changes[0][1:] == ("부", REASON, "(주1)", "(주2)")
    assert [row[-2:] for row in observed.changes[1:]] == [
        ("(주3)", "(주4)"),
        ("(주5)", "(주6)"),
        ("(주7)", "(주8)"),
        ("(주9)", "(주10)"),
    ]


def test_three_shared_columns_stop_before_the_independent_cash_change() -> None:
    section = EARNINGS + CASH
    viewer = _rows(section.replace("주당이익72", "주당이익<BR/>72"))
    _compare(_rows(section, native=True), viewer)
    observed = read_errata(_rows(section))
    assert observed.details is not None
    _, first, second, last = observed.details.changes.rows
    assert [cell.rowspan for cell in first] == [2, 2, 2, 1, 1]
    assert len(second) == 2 and len(last) == 5
    basic, diluted, cash = observed.changes
    assert basic[-2:] == ("기본주당이익72", "기본주당이익159")
    assert diluted[-2:] == ("희석 주당이익155", "희석 주당이익158")
    assert cash[1:] == ("부", "기말의 현금", "4,018,040,106", "5,906,892,107")


def test_full_width_headings_remain_in_order_outside_the_group() -> None:
    rows = HEADINGS + EARNINGS + CASH
    _compare(_rows(rows, native=True), _rows(rows))
    observed = read_errata(_rows(rows))
    assert observed.details is not None
    _, (chapter,), (section,), first, second, last = observed.details.changes.rows
    assert chapter.colspan == section.colspan == 5
    assert (len(first), len(second), len(last)) == (5, 2, 5)


@pytest.mark.parametrize(
    "source,viewer",
    [
        (SHARED_REASON, SHARED_REASON.replace("부</td><td>(주7)", "여</td><td>(주7)")),
        (SHARED_REASON, SHARED_REASON.replace("(주7)</td><td>(주8)", "(주8)</td><td>(주7)")),
        (SHARED_REASON, SHARED_REASON.replace(REASON, "단순오기")),
        (
            SHARED_REASON,
            SHARED_REASON.replace("<td>부</td>", '<td rowspan="5">부</td>', 1).replace(
                "<td>부</td>", ""
            ),
        ),
        (EARNINGS + CASH, EARNINGS + CASH.replace("5,906,892,107", "5,906,892,108")),
        (HEADINGS + EARNINGS, HEADINGS.replace("1. 요약", "2. 요약") + EARNINGS),
        (HEADINGS + EARNINGS + CASH, EARNINGS + HEADINGS + CASH),
    ],
    ids=[
        "flag",
        "swapped-notes",
        "reason",
        "merged-flags",
        "one-won",
        "heading-text",
        "heading-position",
    ],
)
def test_shared_rows_do_not_hide_a_changed_field_or_section(source: str, viewer: str) -> None:
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(_rows(source, native=True), _rows(viewer))


# 에이치엠씨제7호스팩 20261117000141 leaves the flag empty above nested share tables.
SHARES = "<table><tr><td>(주)핑거</td><td>500,000</td><td>6.66</td></tr></table>"


@pytest.mark.parametrize(
    "rows",
    [
        SHARED_REASON.replace("<td>부</td><td>(주3)", "<td>(주3)"),
        SHARED_REASON.replace('<td>부</td><td rowspan="5">', '<td rowspan="5">부</td><td>'),
        EARNINGS.replace('rowspan="2"', 'rowspan="3"', 1) + CASH,
        EARNINGS.replace("희석 주당이익155", "희석 주당이익155</td><td>추가"),
        EARNINGS.replace("<tr><td>희석", HEADINGS + "<tr><td>희석"),
        EARNINGS.replace("기본주당이익72", SHARES),
        HEADINGS.replace('colspan="5"', 'colspan="4"', 1) + CASH,
        HEADINGS.replace("1. 요약재무정보", "") + CASH,
        '<tr><td colspan="5">VII. 주주에 관한 사항</td></tr>'
        "<tr><td>4. 주식 소유현황</td><td><BR/></td><td>기재사항 정정</td>"
        f"<td>{SHARES}</td><td>{SHARES}</td></tr>",
    ],
    ids=[
        "missing-flag",
        "flag-only",
        "unequal-spans",
        "extra-value",
        "heading-overlap",
        "nested-with-shared",
        "short-heading",
        "empty-heading",
        "blank-flag-with-nested",
    ],
)
def test_missing_or_overlapping_fields_are_not_repaired(rows: str) -> None:
    with pytest.raises(
        ValueError, match="merged_errata_cell|incomplete_errata_changes|nested_errata_table"
    ):
        read_errata(_rows(rows))


@pytest.mark.parametrize(
    "source,viewer",
    [
        # 오늘이엔엠 20261116002088, first 정정 후 cell, then synthetic number splits.
        ("9,404(5,654)30,37130,371", "9,404<BR/>(5,654)<BR/>30,371<BR/>30,371"),
        ("30,371", "30,3<BR/>71"),
        ("30,371", "30,<BR/>371"),
        ("-5,654", "-<BR/>5,654"),
        ("+5,654", "+<BR/>5,654"),
        ("(5,654)", "(<BR/>5,654)"),
    ],
    ids=["adjacent-amounts", "digits", "separator", "minus", "plus", "parenthesis"],
)
def test_a_break_is_not_permission_to_join_amounts_or_signs(source: str, viewer: str) -> None:
    native = _rows(CASH.replace("5,906,892,107", source), native=True)
    with pytest.raises(ValueError, match="native_web_errata_mismatch"):
        _compare(native, _rows(CASH.replace("5,906,892,107", viewer)))
