"""Verify issuer KRW references using explicitly modified JTC source excerpts."""

import gzip
import hashlib
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashQuery, CashValue
from dartness.cash.extraction.candidates import StoredCashReport, read_cash_candidates
from dartness.cash.result import CashReportResult
from dartness.cash.verification.viewer_result import attach_verified_viewer
from dartness.cash.workbook import write_cash_matches_workbook
from dartness.cash.workflows.financial_api import query_cash_financial_api
from dartness.cash.workflows.latest import BodyObservation, query_latest_cash
from dartness.cash.workflows.report import inspect_cash_report
from dartness.disclosure_candidate import CandidateKey
from dartness.disclosures.collection import collect_history
from dartness.disclosures.history import FilingHistory, HistoryResponse
from dartness.disclosures.listing import ListRequest
from dartness.disclosures.types import Disclosure
from dartness.query_contract import QueryRun, SnapshotRequest

FIXTURE = Path(__file__).parent / "fixtures" / "cash" / "jtc-issuer-krw"
REPORT = Disclosure(
    "20261030000675",
    "01041828",
    "제이티씨",
    "K",
    "950170",
    "반기보고서 (2026.08)",
    date(2026, 10, 30),
    "제이티씨",
    "",
)
CHECKED_AT = datetime(2026, 12, 8, 7, 24, tzinfo=UTC)
CURRENT = date(2026, 8, 31)
COMPARISON = date(2026, 2, 28)
CURRENT_KRW = Decimal("44169231806")
COMPARISON_KRW = Decimal("62356950931")


@pytest.fixture
def excerpt() -> str:
    return gzip.decompress((FIXTURE / "jtc-cash-excerpt.xml.gz").read_bytes()).decode("utf-8")


def packed(excerpt: str) -> bytes:
    archive = io.BytesIO()
    with ZipFile(archive, "w") as zip:
        zip.writestr(f"{REPORT.receipt}.xml", excerpt)
    return archive.getvalue()


def inspect(excerpt: str, minimum: Decimal, as_of: date = CURRENT) -> CashReportResult:
    return inspect_cash_report(
        REPORT,
        CashQuery(REPORT.corp_code, as_of),
        "separate",
        minimum,
        packed(excerpt),
        CHECKED_AT,
        report_code="11012",
    )


@pytest.mark.parametrize(
    "minimum,status",
    [
        (CURRENT_KRW, "document_match"),
        (CURRENT_KRW + Decimal(1), "document_non_match"),
        (Decimal("50000000000"), "document_non_match"),
    ],
)
def test_issuer_published_reference_compares_exact_current_won(
    excerpt: str, minimum: Decimal, status: str
) -> None:
    origin = json.loads((FIXTURE / "origin.json").read_text(encoding="utf-8"))
    excerpt_hash = hashlib.sha256(excerpt.encode()).hexdigest()
    assert excerpt_hash == origin["excerpt_sha256"]
    assert excerpt_hash != origin["source_document_sha256"]
    result = inspect(excerpt, minimum)
    assert result.status == status
    assert isinstance(result.value, CashValue)
    assert (result.value.as_of, result.value.basis) == (CURRENT, "separate")
    assert result.value.amount_krw == CURRENT_KRW
    assert result.value.raw_amount.raw_value == "44,169,231,806"
    assert result.value.evidence.document_sha256 == excerpt_hash
    assert result.document_sha256 == excerpt_hash
    assert result.to_dict()["source_url"] == REPORT.source_url
    assert result.value.issuer_krw_translation is not None
    assert result.value.issuer_krw_translation.original_jpy == "5,140,320,482"
    assert result.value.issuer_krw_translation.krw_per_jpy == Decimal("8.5927")


def test_comparison_column_uses_its_own_closing_rate_and_published_value(excerpt: str) -> None:
    result = inspect(excerpt, Decimal("50000000000"), COMPARISON)
    assert result.status == "document_match"
    assert isinstance(result.value, CashValue)
    assert (result.value.as_of, result.value.amount_krw) == (COMPARISON, COMPARISON_KRW)


def test_period_discovery_keeps_both_verified_prepared_columns(excerpt: str) -> None:
    key = CandidateKey(REPORT.corp_code, "cash", "cash-and-cash-equivalents", "separate", "KRW")
    result = read_cash_candidates(
        StoredCashReport(REPORT, packed(excerpt)), key, "separate", CHECKED_AT, report_code="11012"
    )
    assert result.failure is None
    assert {candidate.actual_date for candidate in result.candidates} == {CURRENT, COMPARISON}


@pytest.mark.parametrize(
    "original,replacement,count",
    [
        pytest.param('AREGCIK="01041828"', 'AREGCIK="00000001"', 1, id="wrong-company"),
        pytest.param(
            "제공되는 원화 표시 재무정보는 외화 표시 재무 정보의 참고 자료로서",
            "제공되는 재무정보는",
            1,
            id="missing-reference-disclosure",
        ),
        pytest.param("서울외국환중개의 고시", "", 1, id="missing-rate-source"),
        pytest.param(
            "1엔을 원화로 환산한 환율", "100엔을 원화로 환산한 환율", 1, id="wrong-rate-scale"
        ),
        pytest.param(">기말환율<", ">환율<", 1, id="missing-closing-rate"),
        pytest.param(
            'ACODE="ifrs-full_CashAndCashEquivalents"',
            'ACODE="ifrs-full_TradeAndOtherCurrentReceivables"',
            1,
            id="wrong-native-account-tag",
        ),
        pytest.param(
            'ACODE="ifrs-full_CashAndCashEquivalents" '
            'ACONTEXT="CFY2026eHYA_ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_SeparateMember"',
            'ACODE="ifrs-full_CashAndCashEquivalents" '
            'ACONTEXT="PFY2025eHY_ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_ifrs-full_SeparateMember"',
            1,
            id="comparative-native-context-marked-current",
        ),
        pytest.param(">8.5927<", ">9.2835<", 1, id="conflicting-closing-rates"),
        pytest.param("~2026.08</TD>", "~2026.07</TD>", 2, id="no-rate-for-statement-month"),
        pytest.param("(단위 : KRW)", "(단위 : USD)", 1, id="wrong-reference-currency"),
        pytest.param(">재무상태표</TD>", ">연결재무상태표</TD>", 1, id="wrong-reference-scope"),
        pytest.param(
            ">제 33 기 반기말 2026.08.31 현재</TD>",
            ">제 33 기 반기말 2026.08.30 현재</TD>",
            1,
            id="wrong-reference-date",
        ),
        pytest.param(
            ">44,169,231,806<", ">44,169,231,807<", 1, id="published-amount-disagrees-by-one-won"
        ),
    ],
)
def test_unverified_reference_never_becomes_a_confirmed_amount(
    excerpt: str, original: str, replacement: str, count: int
) -> None:
    assert excerpt.count(original) >= count
    suspect = excerpt.replace(original, replacement, count)
    result = inspect(suspect, Decimal(0))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_reference_cannot_cross_the_parent_statement_section(excerpt: str) -> None:
    mark = '</TABLE-GROUP>\n<P></P>\n\n<TABLE ACLASS="NORMAL" AFIXTABLE="N"'
    assert excerpt.count(mark) == 1
    unpaired = excerpt.replace(
        mark, '</TABLE-GROUP>\n</SECTION-2>\n<SECTION-2>\n<TABLE ACLASS="NORMAL" AFIXTABLE="N"'
    )
    result = inspect(unpaired, Decimal(0))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_finance_chapter_must_close_inside_document_body(excerpt: str) -> None:
    closed_at = excerpt.index("</SECTION-1>")
    open_chapter = excerpt[:closed_at] + excerpt[closed_at + len("</SECTION-1>") :]
    result = inspect(open_chapter, Decimal(0))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


def test_two_published_cash_rows_are_ambiguous_even_if_they_agree(excerpt: str) -> None:
    amount_position = excerpt.index(">44,169,231,806<")
    row_start = excerpt.rindex("<TR ", 0, amount_position)
    row_end = excerpt.index("</TR>", amount_position) + len("</TR>")
    duplicate = excerpt[:row_end] + "\n" + excerpt[row_start:row_end] + excerpt[row_end:]
    result = inspect(duplicate, Decimal(0))
    assert result.status == "needs_review"
    assert result.to_dict()["amount_krw"] is None


@pytest.mark.parametrize(
    "old,new",
    [
        (">44,169,231,806<", ">44,169,231,807<"),
        (">　　현금및현금성자산</TE>", ">미지원현금</TE>"),
    ],
)
def test_financial_api_cannot_rescue_an_unverified_issuer_reference(
    excerpt: str, old: str, new: str
) -> None:
    assert old in excerpt
    broken = excerpt.replace(old, new, 1)

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        pytest.fail("the financial API cannot supply the missing issuer reference proof")

    result = query_cash_financial_api(
        REPORT,
        CashQuery(REPORT.corp_code, CURRENT),
        "separate",
        Decimal(0),
        "2026",
        packed(broken),
        CHECKED_AT,
        fetch=fetch,
        report_code="11012",
    )
    assert result.report.status == "needs_review"
    assert result.report.to_dict()["amount_krw"] is None


def test_checked_api_reference_keeps_the_link_to_the_full_filing(excerpt: str) -> None:
    api_row = {
        "rcept_no": REPORT.receipt,
        "corp_code": REPORT.corp_code,
        "bsns_year": "2026",
        "reprt_code": "11012",
        "fs_div": "OFS",
        "sj_div": "BS",
        "account_id": "ifrs-full_CashAndCashEquivalents",
        "account_nm": "현금및현금성자산",
        "currency": "KRW",
        "thstrm_amount": "44169231806",
    }
    result = query_cash_financial_api(
        REPORT,
        CashQuery(REPORT.corp_code, CURRENT),
        "separate",
        CURRENT_KRW,
        "2026",
        packed(excerpt),
        CHECKED_AT,
        fetch=lambda endpoint, params: json.dumps({"status": "000", "list": [api_row]}).encode(),
        report_code="11012",
    )
    assert result.fallback_reason is None and result.report.issuer_krw_translation is not None

    def fetch_page(url: str) -> bytes:
        pytest.fail("the primary JPY table is not the evidence link for the translated value")

    linked, _ = attach_verified_viewer(result.report, result, b"", fetch_page, CHECKED_AT)
    assert linked.status == "document_match"
    assert linked.viewer_link is None
    assert linked.viewer_link_failure == "issuer_reference_table_link_unverified"
    assert linked.to_dict()["source_url"] == REPORT.source_url


def synthetic_history() -> FilingHistory:
    # Source receipt identity is verified. These pages only test application wiring.
    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        assert endpoint == "list.json" and params["corp_code"] == REPORT.corp_code
        filed = REPORT.filed_on.strftime("%Y%m%d")
        if not params["bgn_de"] <= filed <= params["end_de"]:
            return b'{"status":"013"}'
        return json.dumps(
            {
                "status": "000",
                "page_no": 1,
                "page_count": 100,
                "total_count": 1,
                "total_page": 1,
                "list": [
                    {
                        "rcept_no": REPORT.receipt,
                        "corp_code": REPORT.corp_code,
                        "corp_name": REPORT.corp_name,
                        "corp_cls": REPORT.corp_cls,
                        "stock_code": REPORT.stock_code,
                        "report_nm": REPORT.report_name,
                        "rcept_dt": filed,
                        "flr_nm": REPORT.filer_name,
                        "rm": REPORT.remarks,
                    }
                ],
            }
        ).encode()

    request = ListRequest(REPORT.filed_on, CHECKED_AT.date(), REPORT.corp_code)
    manifest, files = collect_history(fetch, request)
    rows = manifest["responses"]
    assert isinstance(rows, list)
    return FilingHistory(
        request,
        tuple(
            HistoryResponse(tuple(r["parameters"].items()), files[r["file"]], r["response_sha256"])
            for r in rows
        ),
        CHECKED_AT,
        CHECKED_AT,
    )


def test_latest_issuer_reference_reaches_workbook_with_rate_and_source(
    excerpt: str, tmp_path: Path
) -> None:
    history = synthetic_history()
    body = f"""<span onclick="openCorpInfoNew('{REPORT.corp_code}', 'x')"></span>
<select id="family"><option value="rcpNo={REPORT.receipt}" title="반기보고서" selected>
{REPORT.filed_on:%Y.%m.%d} 반기보고서</option></select>""".encode()
    # A lower, synthetic threshold exercises an included row. JTC is below the 500억 query.
    minimum = Decimal("44000000000")
    run = QueryRun(SnapshotRequest("cash", "latest", 12), CHECKED_AT)
    latest = query_latest_cash(
        run,
        REPORT.corp_code,
        "separate",
        minimum,
        history,
        (StoredCashReport(REPORT, packed(excerpt)),),
        (BodyObservation(REPORT.receipt, body, CHECKED_AT),),
    )
    assert latest.status == "document_match", latest.reason
    assert latest.report is not None and isinstance(latest.report.value, CashValue)
    assert latest.to_dict()["selected_receipt"] == REPORT.receipt
    assert latest.to_dict()["latest_correction_verified"] is True
    assert latest.report.value.amount_krw == CURRENT_KRW
    result_path = tmp_path / "matches.xlsx"
    write_cash_matches_workbook(
        ((REPORT.corp_name, latest.report),),
        result_path,
        run=run,
        minimum_krw=minimum,
        summary="수정 원문과 합성 목록으로 확인한 표본",
    )
    sheet = load_workbook(result_path).active
    assert sheet is not None and sheet.max_row == 3 and sheet.max_column == 3
    name, amount, basis = sheet[3]
    assert name.hyperlink is not None and name.hyperlink.target == REPORT.source_url
    assert Decimal(str(amount.value)) == Decimal("441.69231806")
    assert "2026.08.31 · 법인 자체(별도)" in str(basis.value)
    assert amount.comment is not None
    for evidence in ("44,169,231,806", "5,140,320,482", "8.5927", "서울외국환중개"):
        assert evidence in amount.comment.text
