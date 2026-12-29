"""Modified Kayang replay using the December survey's explicit third-quarter titles.

The reused XML and viewer continue to describe the 50th term of 계양전기.
Only the title forms and optional quarter on the cover come from the other filings.
"""

from io import BytesIO
from zipfile import ZipFile

import pytest

from dartness.cash.workflows.latest import LatestCashResult
from dartness.corrections.html import read_errata
from tests.cash.corrections import test_errata_presentation as notices
from tests.cash.corrections.test_native_correction import modified_archive

official_pair = notices.official_pair
quarterly_pair = notices.quarterly_pair
type Case = notices.Case
TERM = "(제 50 기)"
TERM_TITLE = "제50기 3분기보고서"


def _replay(case: Case, xml: str, viewer: str | None = None) -> LatestCashResult:
    native = notices._page(native=True, target=xml)
    web = notices._page(native=False, target=viewer if viewer is not None else xml)
    return notices._replay(case, native, web)


def _replace_cover(case: Case, before: str, after: str, *, index: int | None = None) -> Case:
    (history, reports, bodies), pair = case
    edited = tuple(
        modified_archive(report, before.encode(), after.encode())
        if index is None or i == index
        else report
        for i, report in enumerate(reports)
    )
    return (history, edited, bodies), pair


@pytest.mark.parametrize(
    "title",
    [
        "3분기보고서",  # 에프알텍 20261120000540
        "2026년 3분기 보고서",  # 깨끗한나라 20261116002234, 청담글로벌 20261210000121
        "2026년 3분기 분기보고서",  # 미래에셋생명 20261130001510
        "제50기 3분기 분기보고서",  # 태영건설 20261221000261, both covers (제 54 기)
    ],
    ids=["quarter", "year", "year-and-kind", "term-and-kind"],
)
def test_explicit_quarter_matches_september_on_both_covers(
    quarterly_pair: Case, title: str
) -> None:
    notices._assert_corrected(_replay(quarterly_pair, title))


def test_term_and_quarter_written_together_on_both_covers(quarterly_pair: Case) -> None:
    # 롯데손해보험 20261130001683, 제82기 3분기보고서 and (제82기 3분기).
    edited = _replace_cover(quarterly_pair, TERM, "(제50기 3분기)")
    notices._assert_corrected(_replay(edited, TERM_TITLE))


@pytest.mark.parametrize(
    "xml,viewer",
    [
        ("2025년 3분기 보고서", "2025년 3분기 보고서"),
        ("2025년 3분기 보고서", "분기보고서"),
        ("분기보고서", "2025년 3분기 분기보고서"),
        ("제51기 3분기보고서", "제51기 3분기보고서"),
        ("제51기 3분기보고서", "분기보고서"),
        ("분기보고서", "제51기 3분기 분기보고서"),
    ],
    ids=["year", "xml-year", "web-year", "term", "xml-term", "web-term"],
)
def test_qualifier_on_either_notice_must_be_true(
    quarterly_pair: Case, xml: str, viewer: str
) -> None:
    notices._assert_held(_replay(quarterly_pair, xml, viewer), "report_period_mismatch")


@pytest.mark.parametrize("index", [0, 1], ids=["original", "correction"])
@pytest.mark.parametrize(
    "cover",
    ["", "(제 51 기)", "(제50기 2분기)", "(제 50 기)</P><P>(제 51 기)"],
    ids=["missing", "different", "wrong-quarter", "ambiguous"],
)
def test_each_cover_must_confirm_one_term(quarterly_pair: Case, index: int, cover: str) -> None:
    edited = _replace_cover(quarterly_pair, TERM, cover, index=index)
    notices._assert_held(_replay(edited, TERM_TITLE), "report_period_mismatch")


def test_september_end_alone_does_not_establish_the_third_quarter(quarterly_pair: Case) -> None:
    start = 'AUNITVALUE="20260101" HEIGHT="23">2026년 01월 01일'
    july = 'AUNITVALUE="20260701" HEIGHT="23">2026년 07월 01일'
    edited = _replace_cover(quarterly_pair, start, july)
    notices._assert_held(_replay(edited, "3분기보고서"), "report_period_mismatch")


@pytest.mark.parametrize(
    "title",
    [
        "2026년 3분기 보고서 표지",
        "제50기 3분기보고서 (2026.11)",
        "2026년 3분기 반기보고서",
        "2026년 1분기 보고서",
        "20 26년 3분기 보고서",
        "제5 0기 3분기보고서",
    ],
    ids=["cover", "another-month", "wrong-kind", "wrong-quarter", "split-year", "split-term"],
)
def test_no_extra_text_or_broken_numbers(quarterly_pair: Case, title: str) -> None:
    notices._assert_held(_replay(quarterly_pair, title), "report_kind_mismatch")


@pytest.mark.parametrize(
    "original,correction",
    [
        ("분기보고서 (2026.11)", "[기재정정]분기보고서 (2026.11)"),
        ("분기보고서 (2025.09)", "[기재정정]분기보고서 (2026.09)"),
        ("분기보고서 (2026.09)", "[기재정정]반기보고서 (2026.09)"),
        ("분기보고서 (2026.09)", "분기보고서 (2026.09)"),
    ],
    ids=["filing-month", "different-year", "different-kind", "missing-marker"],
)
def test_listing_must_still_identify_the_pair(original: str, correction: str) -> None:
    notice = read_errata(notices._page(native=False, target="3분기보고서"))
    with pytest.raises(ValueError, match="report_period_mismatch"):
        notice.check_listing(original, correction)


@pytest.mark.parametrize("index", [0, 1], ids=["original", "correction"])
@pytest.mark.parametrize("missing", [True, False], ids=["missing", "one-won"])
def test_new_title_still_requires_both_statements_in_each_report(
    quarterly_pair: Case, index: int, missing: bool
) -> None:
    (history, reports, bodies), pair = quarterly_pair
    report = reports[index]
    with ZipFile(BytesIO(report.archive)) as archive:
        xml = archive.read(report.disclosure.receipt + ".xml")
    start = xml.index(b'<TABLE-GROUP ACLASS="{XBRL}CF_S">')
    end = xml.index(b"</TABLE-GROUP>", start) + len(b"</TABLE-GROUP>")
    flow = xml[start:end]
    assert flow.count(b"10,755,725,263") == 1
    change = b"" if missing else flow.replace(b"10,755,725,263", b"10,755,725,264")
    versions = list(reports)
    versions[index] = modified_archive(report, flow, change)
    edited = (history, tuple(versions), bodies), pair
    result = _replay(edited, "2026년 3분기 보고서")
    assert result.status == "needs_review" and result.report is None
    assert result.to_dict()["latest_correction_verified"] is False
