"""Fixed-response tests for the manual sample; these are not live DART evaluations."""

import hashlib
import io
import json
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from dartness.dart_smoke import CollectionError
from dartness.small_cash_e2e import Capture, run_sample
from tests.cash.workflows.test_latest_cash import CORP, body, synthetic
from tests.cash.workflows.test_latest_cash_guards import archive_with


def fixture() -> tuple[date, dict[str, bytes]]:
    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Seoul")).date()
    source = synthetic(False)
    receipt = source.disclosure.receipt
    with zipfile.ZipFile(io.BytesIO(source.archive)) as archive:
        text = archive.read(receipt + ".xml").decode()
    text = text.replace("2024", "PRIOR").replace("2025", str(today.year - 1))
    text = text.replace("PRIOR", str(today.year - 2))
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr(receipt + ".xml", text)
    filed = today.replace(day=1)
    source = replace(source, disclosure=replace(source.disclosure, filed_on=filed))
    registry = io.BytesIO()
    with zipfile.ZipFile(registry, "w") as archive:
        archive.writestr(
            "CORPCODE.xml",
            f"<result><list><corp_code>{CORP}</corp_code>"
            "<stock_code>267270</stock_code><corp_name>시험법인</corp_name></list></result>",
        )
    row = {
        "rcept_no": receipt,
        "corp_code": CORP,
        "corp_name": "시험법인",
        "corp_cls": "Y",
        "stock_code": "267270",
        "report_nm": f"사업보고서 ({today.year - 1}.12)",
        "rcept_dt": filed.strftime("%Y%m%d"),
        "flr_nm": "시험법인",
        "rm": "",
    }
    return today, {
        "corpCode.xml": registry.getvalue(),
        "company.json": json.dumps(
            {
                "status": "000",
                "corp_code": CORP,
                "stock_code": "267270",
                "corp_name": "시험법인",
                "corp_cls": "Y",
            }
        ).encode(),
        "list.json": json.dumps(
            {
                "status": "000",
                "page_no": 1,
                "page_count": 100,
                "total_count": 1,
                "total_page": 1,
                "list": [row],
            }
        ).encode(),
        "document.xml": raw.getvalue(),
        "body": body(source).payload,
    }


def test_fixed_sample_collects_and_preserves_a_known_nonmatch() -> None:
    today, payloads = fixture()
    result, files = run_sample(
        lambda e, p: payloads[e],
        lambda u: payloads["body"],
        ("267270",),
        today.replace(day=1),
        today,
    )
    assert result["api_requests"] == 4
    assert result["web_requests"] == 1  # no unverified table URL is fetched
    assert result["counts"] == {"document_non_match": 1}
    assert result["all_values_verified"] is True
    assert result["scope"] == "explicit_live_sample_not_market_universe"
    assert files["matches.xlsx"].startswith(b"PK")
    entries = result["companies"]
    assert isinstance(entries, list)
    query = entries[0]["query_result"]
    assert query["selected_report"]["amount_krw"] == "700"


def test_sample_preserves_registry_failure_for_every_target() -> None:
    today, _ = fixture()

    def failed(endpoint: str, params: dict[str, str]) -> bytes:
        raise CollectionError("network_error")

    result, files = run_sample(
        failed, lambda u: b"", ("267270", "005290"), today.replace(day=1), today
    )
    assert result["counts"] == {"needs_review": 2}
    assert result["all_values_verified"] is False
    assert result["api_requests"] == 1 and result["web_requests"] == 0
    assert "matches.xlsx" in files


def test_sample_records_structured_table_issue_alongside_original_diagnostic() -> None:
    today, payloads = fixture()
    archived = replace(synthetic(False), archive=payloads["document.xml"])
    payloads["document.xml"] = archive_with(archived, b">700<", b">-<").archive
    result, _ = run_sample(
        lambda e, p: payloads[e],
        lambda u: payloads["body"],
        ("267270",),
        today.replace(day=1),
        today,
    )
    entries = result["companies"]
    assert isinstance(entries, list)
    entry = entries[0]
    assert entry["status"] == "needs_review"
    assert entry["reason"] == entry["query_result"]["reason"]
    assert entry["review_reason"] == "cash_amount_unit_unresolved"


def test_sample_rejects_too_many_targets_before_network() -> None:
    today, _ = fixture()

    def forbidden(endpoint: str, params: dict[str, str]) -> bytes:
        pytest.fail("invalid input must not make requests")

    with pytest.raises(ValueError, match="one_or_two_explicit_stocks_required"):
        run_sample(forbidden, lambda u: b"", ("267270", "005290", "005930"), today, today)


def test_sample_budgets_count_failed_attempts_and_stop_before_next_call() -> None:
    api_calls, web_calls = [], []

    def api(endpoint: str, params: dict[str, str]) -> bytes:
        api_calls.append(endpoint)
        raise CollectionError("network_error")

    def web(url: str) -> bytes:
        web_calls.append(url)
        raise ValueError("viewer_transport_error")

    capture = Capture(api, web)
    for _ in range(20):
        with pytest.raises(CollectionError, match="network_error"):
            capture.api("list.json", {})
    with pytest.raises(CollectionError, match="sample_api_budget_exhausted"):
        capture.api("list.json", {})
    for _ in range(6):
        with pytest.raises(ValueError, match="viewer_transport_error"):
            capture.page("test")
    with pytest.raises(ValueError, match="sample_web_budget_exhausted"):
        capture.page("test")
    assert len(api_calls) == 20 and len(web_calls) == 6 and len(capture.requests) == 26


@pytest.mark.parametrize("failure", ["profile", "history", "archive", "body"])
def test_sample_retains_partial_sources_without_inventing_a_value(failure: str) -> None:
    today, payloads = fixture()
    if failure == "profile":
        payloads["company.json"] = b'{"status":"000","corp_code":"99999999"}'
    elif failure == "history":
        payloads["list.json"] = b'{"status":"013"}'
    elif failure == "archive":
        payloads["document.xml"] = b"broken"

    def web(url: str) -> bytes:
        raise ValueError("viewer_transport_error")

    result, files = run_sample(
        lambda e, p: payloads[e], web, ("267270",), today.replace(day=1), today
    )
    assert result["counts"] == {"needs_review": 1}
    assert result["all_values_verified"] is False
    entries = result["companies"]
    assert isinstance(entries, list)
    expected = {
        "profile": "sample_listed_profile_mismatch",
        "history": "sample_periodic_count_outside_one_or_two",
        "archive": "invalid_xml",
        "body": "viewer_transport_error",
    }
    assert entries[0]["reason"] == expected[failure]
    assert "query_result" not in entries[0]
    assert any(k.startswith("raw/api-") for k in files)
    assert files["matches.xlsx"].startswith(b"PK")


def test_sample_writes_a_confirmed_match_in_the_existing_workbook() -> None:
    from openpyxl import load_workbook

    today, payloads = fixture()
    with zipfile.ZipFile(io.BytesIO(payloads["document.xml"])) as archive:
        name = archive.namelist()[0]
        xml = archive.read(name).replace(b">700<", b">60000000000<")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(name, xml)
    payloads["document.xml"] = data.getvalue()
    result, files = run_sample(
        lambda e, p: payloads[e],
        lambda u: payloads["body"],
        ("267270",),
        today.replace(day=1),
        today,
    )
    assert result["counts"] == {"document_match": 1}
    assert result["workbook"] == {
        "bytes": len(files["matches.xlsx"]),
        "sha256": hashlib.sha256(files["matches.xlsx"]).hexdigest(),
    }
    workbook = load_workbook(io.BytesIO(files["matches.xlsx"]))
    sheet = workbook.active
    assert sheet is not None and sheet.max_row == 3
    assert sheet["A3"].value == "시험법인" and sheet["B3"].value == 600
    assert sheet["A3"].hyperlink is None
    assert "근거 위치 확인 필요" in sheet["B3"].comment.text
    assert sheet["B3"].alignment.horizontal == "left" and sheet["B3"].font.sz == 10


@pytest.mark.parametrize("amount,status", [("700", "document_non_match"), ("1", "needs_review")])
def test_optional_financial_api_preserves_budget_audit_and_conflict(
    amount: str,
    status: str,
) -> None:
    today, payloads = fixture()
    receipt = json.loads(payloads["list.json"])["list"][0]["rcept_no"]
    calls: list[str] = []

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        calls.append(endpoint)
        if endpoint == "fnlttSinglAcntAll.json":
            return json.dumps(
                {
                    "status": "000",
                    "list": [
                        {
                            "corp_code": CORP,
                            "rcept_no": receipt,
                            "bsns_year": str(today.year - 1),
                            "reprt_code": "11011",
                            "sj_div": "BS",
                            "account_id": "ifrs-full_CashAndCashEquivalents",
                            "account_nm": "현금및현금성자산",
                            "currency": "KRW",
                            "thstrm_amount": amount,
                        }
                    ],
                }
            ).encode()
        return payloads[endpoint]

    audit, files = run_sample(
        fetch,
        lambda u: payloads["body"],
        ("267270",),
        today.replace(day=1),
        today,
        financial_api_business_year=str(today.year - 1),
    )
    assert calls.count("fnlttSinglAcntAll.json") == 1
    assert audit["api_requests"] == 5 and audit["api_limit"] == 20
    assert audit["counts"] == {status: 1}
    entries = audit["companies"]
    assert isinstance(entries, list)
    result = entries[0]["query_result"]
    assert result["financial_api"]["responses_received"] == 1
    assert result["selected_report"]["amount_krw"] == ("700" if amount == "700" else None)
    assert any("fnlttSinglAcntAll.json" in name for name in files)


def test_sample_operational_financial_api_error_stops_completed_report() -> None:
    today, payloads = fixture()

    def failed(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "fnlttSinglAcntAll.json":
            raise CollectionError("rate_limit")
        return payloads[endpoint]

    with pytest.raises(CollectionError, match="rate_limit"):
        run_sample(
            failed,
            lambda u: payloads["body"],
            ("267270",),
            today.replace(day=1),
            today,
            financial_api_business_year=str(today.year - 1),
        )


def test_api_sample_cannot_complete_after_day_changes_during_workbook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import timedelta
    from decimal import Decimal
    from pathlib import Path

    from dartness import small_cash_e2e as sample
    from dartness.cash.result import CashReportResult
    from dartness.cash.workbook import write_cash_matches_workbook
    from dartness.query.contract import QueryRun

    today, payloads = fixture()
    changed = False

    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> "Clock":
            instant = datetime.now(UTC) + timedelta(days=int(changed))
            return cls.fromtimestamp(instant.timestamp(), UTC)

    def write(
        rows: tuple[tuple[str, CashReportResult], ...],
        output: Path,
        *,
        run: QueryRun,
        minimum_krw: Decimal,
        summary: str,
        review_rows: tuple[tuple[str, str, str], ...] | None = None,
    ) -> None:
        nonlocal changed
        write_cash_matches_workbook(
            rows,
            output,
            run=run,
            minimum_krw=minimum_krw,
            summary=summary,
            review_rows=review_rows,
        )
        changed = True

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "fnlttSinglAcntAll.json":
            return b'{"status":"013"}'
        return payloads[endpoint]

    monkeypatch.setattr(sample, "datetime", Clock)
    monkeypatch.setattr(sample, "write_cash_matches_workbook", write)
    with pytest.raises(CollectionError, match="execution_day_changed"):
        run_sample(
            fetch,
            lambda u: payloads["body"],
            ("267270",),
            today.replace(day=1),
            today,
            financial_api_business_year=str(today.year - 1),
        )


def test_sample_document_only_holds_conflicting_viewer() -> None:
    from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling

    today, payloads = fixture()
    receipt = json.loads(payloads["list.json"])["list"][0]["rcept_no"]
    payloads["body"] += (
        "<script>var node1 = {};"
        "node1['text'] = \"4-1. 재무상태표\";"
        f"node1['rcpNo'] = \"{receipt}\";"
        "node1['dcmNo'] = \"1\";node1['eleId'] = \"2\";node1['offset'] = \"0\";"
        "node1['length'] = \"3\";node1['dtd'] = \"dart4.xsd\";</script>"
    ).encode()
    section = WithNoFiling().web("https://dart.fss.or.kr/report/viewer.do")
    assert b">700<" in section
    result, _ = run_sample(
        lambda e, p: payloads[e],
        lambda u: section.replace(b">700<", b">999<")
        if "/report/viewer.do" in u
        else payloads["body"],
        ("267270",),
        today.replace(day=1),
        today,
    )
    assert result["web_requests"] == 2
    assert result["counts"] == {"needs_review": 1}
    assert result["all_values_verified"] is False
