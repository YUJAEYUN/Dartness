"""Use two archived Samsung filing rows with anonymized filer names and synthetic pages."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from dartness.listed_live_check import main, run_check

EXECUTED = datetime(2026, 12, 8, tzinfo=UTC)
SAMSUNG = "00126380"
DONGJIN = "00118804"

# Source: b023e7a, 005930/history/history/response-03.json, received 2026-11-27.
ORIGINAL = {
    "corp_code": SAMSUNG,
    "corp_name": "삼성전자",
    "stock_code": "005930",
    "corp_cls": "Y",
    "report_nm": "임원ㆍ주요주주특정증권등소유상황보고서",
    "rcept_no": "20261127000031",
    "flr_nm": "sample filer name",
    "rcept_dt": "20261127",
    "rm": "정",
}
CORRECTION = ORIGINAL | {
    "report_nm": "[기재정정]임원ㆍ주요주주특정증권등소유상황보고서",
    "rcept_no": "20261127001233",
    "rm": "",
}


def _page(rows: list[dict[str, str]], number: int, total: int) -> bytes:
    return json.dumps(
        {
            "status": "000",
            "page_no": number,
            "page_count": 100,
            "total_count": total,
            "total_page": (total + 99) // 100,
            "list": rows,
        }
    ).encode()


class ComparisonDart:
    def __init__(
        self,
        second_market_row: dict[str, str] = CORRECTION,
        *,
        first_market_row: dict[str, str] = ORIGINAL,
    ) -> None:
        unrelated = [
            ORIGINAL | {"corp_code": "00000023", "rcept_no": f"202611278{index:05d}"}
            for index in range(99)
        ]
        self.responses = {
            (None, "1"): _page([*unrelated, first_market_row], 1, 101),
            (None, "2"): _page([second_market_row], 2, 101),
            (DONGJIN, "1"): b'{"status":"013","message":"opaque upstream message"}',
            (SAMSUNG, "1"): _page([ORIGINAL, CORRECTION], 1, 2),
        }
        self.calls: list[tuple[str | None, str]] = []

    def __call__(self, endpoint: str, params: dict[str, str]) -> bytes:
        assert endpoint == "list.json"
        code, page = params.get("corp_code"), params["page_no"]
        expected: dict[str, str] = {
            "page_no": page,
            "page_count": "100",
            "bgn_de": "20261127",
            "end_de": "20261127",
            "last_reprt_at": "N",
            "sort": "date",
            "sort_mth": "asc",
        }
        if code is not None:
            expected["corp_code"] = code
        assert params == expected
        self.calls.append((code, page))
        return self.responses[(code, page)]


def test_matches_complete_market_pages_to_independent_direct_calls() -> None:
    fetch = ComparisonDart()
    report = run_check("compare", 20, EXECUTED, fetch=fetch, clock=lambda: EXECUTED)
    assert fetch.calls == [(None, "1"), (None, "2"), (DONGJIN, "1"), (SAMSUNG, "1")]
    assert report["status"] == "comparison_matched"
    assert report["requests_attempted"] == report["responses_received"] == 4
    assert report["market_requests"] == report["direct_requests"] == 2
    assert report["market_pagination_complete"] is True
    assert report["market_rows"] == 101
    evidence = report["comparison_evidence"]
    assert isinstance(evidence, dict)
    market_pages = evidence["market_pages"]
    for number, recorded in enumerate(market_pages, 1):
        assert (
            recorded["response_sha256"]
            == hashlib.sha256(fetch.responses[(None, str(number))]).hexdigest()
        )
    expected_request = (
        b'{"endpoint":"list.json","parameters":{"bgn_de":"20261127","end_de":"20261127",'
        b'"last_reprt_at":"N","page_count":"100","page_no":"1","sort":"date","sort_mth":"asc"}}'
    )
    assert market_pages[0]["request_sha256"] == hashlib.sha256(expected_request).hexdigest()
    assert report["no_result_case_observed"] is True
    assert report["correction_marker_case_observed"] is True
    assert report["full_population_or_pagination_complete"] is False
    assert report["financial_or_correction_verification"] is False
    dongjin, samsung = evidence["companies"]
    assert dongjin["direct_listing"]["rows"] == 0
    assert samsung["direct_listing"] == samsung["market_projection"]
    assert samsung["direct_listing"]["rows"] == 2
    assert samsung["direct_listing"]["correction_marker_rows"] == 2
    assert "sample filer name" not in json.dumps(report, ensure_ascii=False)
    assert "opaque upstream message" not in json.dumps(report, ensure_ascii=False)


@pytest.mark.parametrize(
    "market_change,expected_missing,expected_changed",
    [
        ({"corp_code": "00000024"}, ["20261127001233"], []),
        ({"report_nm": ORIGINAL["report_nm"]}, [], ["20261127001233"]),
        ({"rm": "유"}, [], ["20261127001233"]),
    ],
)
def test_detects_missing_receipt_and_changed_markers_at_equal_page_counts(
    market_change: dict[str, str], expected_missing: list[str], expected_changed: list[str]
) -> None:
    result = run_check(
        "compare",
        20,
        EXECUTED,
        fetch=ComparisonDart(CORRECTION | market_change),
        clock=lambda: EXECUTED,
    )
    assert result["status"] == "comparison_mismatched"
    evidence = result["comparison_evidence"]
    assert isinstance(evidence, dict)
    samsung = evidence["companies"][1]
    differences = result["differences"]
    assert isinstance(differences, list)
    (difference,) = differences
    assert samsung["match"] is False
    assert difference["corp_code"] == SAMSUNG
    assert difference["missing_from_market"] == expected_missing
    assert difference["changed_receipts"] == expected_changed
    assert samsung["direct_listing"]["rows_sha256"] != samsung["market_projection"]["rows_sha256"]


def test_both_listings_omitting_archived_correction_cannot_pass() -> None:
    fetch = ComparisonDart(CORRECTION | {"corp_code": "00000024"})
    fetch.responses[(SAMSUNG, "1")] = _page([ORIGINAL], 1, 1)
    result = run_check("compare", 20, EXECUTED, fetch=fetch, clock=lambda: EXECUTED)
    assert result["status"] == "comparison_incomplete"
    assert result["matched_comparison_count"] == 2
    assert result["no_result_case_observed"] is True
    assert result["correction_marker_case_observed"] is False


def test_both_listings_swapping_the_sample_companies_cannot_pass() -> None:
    original = ORIGINAL | {"corp_code": DONGJIN}
    correction = CORRECTION | {"corp_code": DONGJIN}
    fetch = ComparisonDart(correction, first_market_row=original)
    fetch.responses[(DONGJIN, "1")] = _page([original, correction], 1, 2)
    fetch.responses[(SAMSUNG, "1")] = b'{"status":"013"}'
    result = run_check("compare", 20, EXECUTED, fetch=fetch, clock=lambda: EXECUTED)
    assert result["status"] == "comparison_incomplete"
    assert result["matched_comparison_count"] == 2
    assert result["no_result_case_observed"] is False
    assert result["correction_marker_case_observed"] is False


def test_pagination_consumes_shared_budget_before_any_direct_call() -> None:
    fetch = ComparisonDart()
    result = run_check("compare", 2, EXECUTED, fetch=fetch, clock=lambda: EXECUTED)
    assert result["status"] == "failed"
    assert result["error_code"] == "live_request_budget"
    assert result["requests_attempted"] == 2
    assert fetch.calls == [(None, "1"), (None, "2")]


def test_provider_limit_stops_after_first_market_page() -> None:
    fetch = ComparisonDart()
    fetch.responses[(None, "1")] = b'{"status":"020","message":"opaque upstream message"}'
    result = run_check("compare", 20, EXECUTED, fetch=fetch, clock=lambda: EXECUTED)
    assert result["status"] == "failed"
    assert result["error_code"] == "rate_limit"
    assert fetch.calls == [(None, "1")]
    assert "opaque upstream message" not in json.dumps(result)


def test_manual_entry_writes_mismatch_report_and_returns_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetch = ComparisonDart(CORRECTION | {"rm": "유"})
    report = run_check("compare", 20, EXECUTED, fetch=fetch, clock=lambda: EXECUTED)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DART_API_KEY", "x" * 40)
    monkeypatch.setenv("LISTED_CHECK_MODE", "compare")
    monkeypatch.setattr("dartness.listed_live_check.run_check", lambda *args, **kwargs: report)
    assert main() == 1
    written = json.loads((tmp_path / "work/listed-live-check/report.json").read_text())
    assert written["status"] == "comparison_mismatched"
    output = capsys.readouterr().out
    assert '"market_requests": 2' in output
    evidence = json.loads(output.split("Listing comparison evidence: ")[1])
    assert "request_sha256" in evidence["market_pages"][0]
    assert "response_sha256" in evidence["market_pages"][0]
    assert "rows_sha256" in evidence["companies"][1]["direct_listing"]
    assert "x" * 40 not in output
    assert "20261127001233" not in output
    assert "sample filer name" not in output
