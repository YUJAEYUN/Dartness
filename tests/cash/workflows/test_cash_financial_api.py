"""Reused actual API/report development inputs; gold fixed before this implementation."""

import hashlib
import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashValue
from dartness.cash.result import FinancialCashResult
from dartness.cash.workflows.financial_api import query_cash_financial_api
from dartness.cash_report import main
from dartness.disclosures.responses import CollectionError
from tests import FIXTURES
from tests.cash.test_cash_workbook import cli_args
from tests.cash.workflows.test_cash_report import ARCHIVE, NOW, QUERY, D, main_bytes, packed

FIXTURE = FIXTURES / "cash/financial-api"
RAW = (FIXTURE / "023910-OFS.json").read_bytes()
ORIGIN = json.loads((FIXTURE / "origin.json").read_text())


def query(
    payload: bytes = RAW, archive: bytes = ARCHIVE
) -> tuple[FinancialCashResult, list[tuple[str, dict[str, str]]]]:
    calls: list[tuple[str, dict[str, str]]] = []

    def fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        calls.append((endpoint, dict(parameters)))
        return payload

    result = query_cash_financial_api(
        D, QUERY, "standalone", Decimal("40000000000"), "2025", archive, NOW, fetch=fetch
    )
    return result, calls


def cash_row(data: dict[str, object]) -> dict[str, object]:
    rows = data["list"]
    assert isinstance(rows, list)
    return next(
        row
        for row in rows
        if isinstance(row, dict)
        and row["sj_div"] == "BS"
        and row["account_id"] == "ifrs-full_CashAndCashEquivalents"
    )


def test_actual_api_response_uses_current_krw_and_exact_existing_gold() -> None:
    assert hashlib.sha256(RAW).hexdigest() == ORIGIN["sha256"]
    result, calls = query()
    assert calls == [
        (
            "fnlttSinglAcntAll.json",
            {"corp_code": D.corp_code, "bsns_year": "2025", "reprt_code": "11011", "fs_div": "OFS"},
        )
    ]
    assert result.fallback_reason is None
    assert result.report.status == "document_match"
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.amount_krw == Decimal("43972786132")
    assert result.report.value.raw_amount.raw_value == "43972786132"
    assert result.report.value.raw_amount.unit == "원"
    assert result.report.value.evidence.document_sha256 == ORIGIN["sha256"]
    assert result.report.to_dict()["latest_correction_verified"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("corp_code", "00000001"),
        ("rcept_no", "20260101000001"),
        ("bsns_year", "2024"),
        ("reprt_code", "11012"),
        ("currency", "USD"),
        ("currency", None),
        ("thstrm_amount", None),
        ("thstrm_amount", "-"),
        ("account_id", "dart_CashAndDuefromBanks"),
        ("account_nm", "현금및예치금"),
        ("fs_div", "CFS"),
    ],
)
def test_bad_api_row_falls_back_without_using_its_amount(field: str, value: object) -> None:
    data = json.loads(RAW)
    row = cash_row(data)
    row[field] = value
    result, calls = query(json.dumps(data).encode())
    assert len(calls) == 1 and result.fallback_reason is not None
    audit = result.to_dict()["financial_api"]
    assert isinstance(audit, dict) and audit["path"] == "document_fallback"
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.amount_krw == Decimal("43972786132")


def test_duplicate_cash_and_missing_cash_are_not_arbitrarily_selected() -> None:
    data = json.loads(RAW)
    row = cash_row(data)
    data["list"].append(dict(row))
    assert (
        query(json.dumps(data).encode())[0].fallback_reason == "api_cash_row_missing_or_duplicate"
    )
    data["list"] = [r for r in data["list"] if r["account_id"] != row["account_id"]]
    assert (
        query(json.dumps(data).encode())[0].fallback_reason == "api_cash_row_missing_or_duplicate"
    )


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b'{"status":"013"}',
        b'{"status":"000","list":[]}',
        b'{"status":"000","status":"000"}',
    ],
)
def test_malformed_or_no_data_preserves_document_fallback(payload: bytes) -> None:
    result, _ = query(payload)
    assert result.fallback_reason is not None and result.report.status == "document_match"


@pytest.mark.parametrize("status", ["010", "020", "800"])
def test_api_errors_stop_instead_of_hiding_operational_failures(status: str) -> None:
    with pytest.raises(CollectionError):
        query(json.dumps({"status": status}).encode())


def test_wrong_company_group_and_period_prevent_api_calls() -> None:
    for raw in (
        main_bytes().replace(b'AREGCIK="00113128"', b'AREGCIK="00000001"', 1),
        main_bytes().replace(b"{XBRL}BS_S", b"{XBRL}BS_C"),
    ):
        result, calls = query(archive=packed(raw))
        assert calls == [] and result.report.status == "needs_review"
    fetched: list[str] = []

    def fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        fetched.append(endpoint)
        return RAW

    result = query_cash_financial_api(
        D,
        replace(QUERY, as_of=QUERY.as_of.replace(year=2000)),
        "standalone",
        Decimal(0),
        "2025",
        ARCHIVE,
        NOW,
        fetch=fetch,
    )
    assert fetched == [] and result.report.status == "needs_review"


def test_comparative_amount_is_not_used_when_current_amount_missing() -> None:
    data = json.loads(RAW)
    row = cash_row(data)
    row["frmtrm_amount"] = "999999999999999999"
    row["thstrm_amount"] = ""
    assert query(json.dumps(data).encode())[0].fallback_reason == "api_invalid_current_amount"


def test_cli_replay_keeps_three_columns_and_verified_table_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    args += ["--financial-api-json", str(FIXTURE / "023910-OFS.json"), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)

    def forbidden(*args: object) -> bytes:
        pytest.fail("saved response must never make API or viewer calls")

    monkeypatch.setattr("dartness.cash_report.fetch_bytes", forbidden)
    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbidden)
    assert main() == 0
    report = json.loads((tmp_path / "result.json").read_text())
    assert report["financial_api"]["path"] == "financial_api"
    assert report["financial_api_execution"]["network_api_calls"] == 0
    assert report["amount_krw"] == "43972786132"
    assert report["table_link"]["status"] == "verified_table_section"
    sheet = load_workbook(tmp_path / "result.xlsx").worksheets[0]
    assert sheet.max_column == 3 and sheet["A3"].value == "대한약품"
    assert Decimal(str(sheet["B3"].value)) == Decimal("439.72786132")
    assert sheet["A3"].hyperlink is not None


@pytest.mark.parametrize("wrong", ["1", "999999999999999999999999999999999999999999"])
def test_api_document_conflict_holds_even_if_api_changes_condition(wrong: str) -> None:
    data = json.loads(RAW)
    cash_row(data)["thstrm_amount"] = wrong
    result, _ = query(json.dumps(data).encode())
    assert result.review_reason == "api_document_amount_mismatch"
    assert result.fallback_reason is None
    assert result.document_amount_check == "mismatch"
    assert result.report.status == "needs_review" and result.report.value is None
    assert result.conflicting_amounts == (wrong, "43972786132")
    assert result.difference_krw == str(int(wrong) - 43972786132)


def test_cli_saved_api_without_viewers_stays_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    for option in ("--viewer-main", "--viewer-section"):
        i = args.index(option)
        del args[i : i + 2]
    args += ["--financial-api-json", str(FIXTURE / "023910-OFS.json"), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)

    def forbidden(*args: object) -> bytes:
        pytest.fail("offline replay must not fetch viewers")

    monkeypatch.setattr("dartness.cash_report.fetch_dart_viewer", forbidden)
    assert main() == 0
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["table_link"]["failure"] == "offline_viewer_inputs_unavailable"
    assert result["financial_api"]["responses_received"] == 1
    assert result["financial_api_execution"]["network_api_calls"] == 0


def test_cli_live_mode_uses_existing_keyed_fetch_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    args += ["--financial-api", "--business-year", "2025"]
    calls: list[tuple[str, dict[str, str]]] = []
    key = "A" * 40

    def fetch(endpoint: str, parameters: dict[str, str], supplied_key: str) -> bytes:
        assert supplied_key == key
        calls.append((endpoint, dict(parameters)))
        return RAW

    monkeypatch.setenv("DART_API_KEY", key)
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr("dartness.cash_report.fetch_bytes", fetch)
    assert main() == 0
    assert len(calls) == 1 and calls[0][0] == "fnlttSinglAcntAll.json"
    raw = (tmp_path / "result.json").read_text()
    assert key not in raw
    assert json.loads(raw)["financial_api_execution"]["network_api_calls"] == 1


@pytest.mark.parametrize(
    "extra",
    [
        ["--financial-api"],
        ["--business-year", "2025"],
        ["--financial-api", "--business-year", "2025", "--recorded-interpretation", "unused.json"],
    ],
)
def test_invalid_api_cli_options_never_call_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json") + extra
    monkeypatch.setattr(sys, "argv", args)

    def forbidden(*args: object) -> bytes:
        pytest.fail("invalid request must fail before fetch")

    monkeypatch.setattr("dartness.cash_report.fetch_bytes", forbidden)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not (tmp_path / "result.json").exists()


@pytest.mark.parametrize(
    "report_code,native_code,title,end,visible",
    [
        ("11013", "11013", "분기보고서", "20250331", "2025년 03월 31일"),
        ("11012", "11012", "반기보고서", "20250630", "2025년 06월 30일"),
        ("11014", "11013", "분기보고서", "20250930", "2025년 09월 30일"),
    ],
)
def test_synthetic_periodic_routing_uses_native_date_not_year_end(
    report_code: str, native_code: str, title: str, end: str, visible: str
) -> None:
    from datetime import date

    raw = main_bytes().replace(b'ACODE="11011"', f'ACODE="{native_code}"'.encode())
    raw = raw.replace("사업보고서".encode(), title.encode())
    raw = raw.replace(b'AUNITVALUE="20251231"', f'AUNITVALUE="{end}"'.encode())
    raw = raw.replace("2025년 12월 31일".encode(), visible.encode())
    data = json.loads(RAW)
    for row in data["list"]:
        row["reprt_code"] = report_code
    requested = replace(QUERY, as_of=date(int(end[:4]), int(end[4:6]), int(end[6:])))
    seen: list[str] = []

    def fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        seen.append(parameters["reprt_code"])
        return json.dumps(data).encode()

    result = query_cash_financial_api(
        D,
        requested,
        "standalone",
        Decimal(0),
        "2025",
        packed(raw),
        NOW,
        fetch=fetch,
        report_code=report_code,
    )
    assert seen == [report_code] and result.fallback_reason is None
    assert isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == requested.as_of
    # Synthetic routing case: unchanged old annual table is deliberately not a quarter answer.
    assert result.document_amount_check == "unavailable"


def test_invalid_archive_holds_without_spending_an_api_request() -> None:
    result, calls = query(archive=b"not a ZIP")
    assert calls == [] and result.report.status == "needs_review"
    assert result.fallback_reason is not None and result.fallback_reason.startswith("api_document_")


def test_shortened_period_with_same_month_count_does_not_spend_api_request() -> None:
    raw = main_bytes().replace(b'AUNITVALUE="20250101"', b'AUNITVALUE="20250131"')
    raw = raw.replace("2025년 01월 01일".encode(), "2025년 01월 31일".encode())
    result, calls = query(archive=packed(raw))
    assert calls == []
    assert result.fallback_reason == "api_native_report_duration_mismatch"
    assert result.report.status == "document_match"


@pytest.mark.parametrize("minimum", ["0", "40000000000"])
def test_api_viewer_conflict_holds_matches_and_nonmatches_in_json_and_excel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minimum: str
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    # Explicitly modified source: the native parser cannot identify the cash row.
    (tmp_path / "source.zip").write_bytes(
        packed(main_bytes().replace("현금및현금성자산".encode(), "미지원현금".encode()))
    )
    data = json.loads(RAW)
    cash_row(data)["thstrm_amount"] = "1"
    api = tmp_path / "api.json"
    api.write_text(json.dumps(data))
    args[args.index("--minimum-krw") + 1] = minimum
    args += ["--financial-api-json", str(api), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 2
    output = json.loads((tmp_path / "result.json").read_text())
    assert output["status"] == "needs_review" and output["amount_krw"] is None
    assert output["financial_api"]["review_reason"] == "api_viewer_amount_mismatch"
    assert output["financial_api"]["path"] == "needs_review"
    assert output["financial_api"]["difference_krw"] == "-43972786131"
    sheet = load_workbook(tmp_path / "result.xlsx").worksheets[0]
    assert sheet["B3"].value is None
    assert "대한약품" not in [cell.value for row in sheet for cell in row]


def test_api_native_conflict_is_not_exported_as_a_lead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    data = json.loads(RAW)
    cash_row(data)["thstrm_amount"] = "1"
    api = tmp_path / "api.json"
    api.write_text(json.dumps(data))
    args += ["--financial-api-json", str(api), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 2
    output = json.loads((tmp_path / "result.json").read_text())
    assert output["status"] == "needs_review" and output["amount_krw"] is None
    assert output["financial_api"]["path"] == "needs_review"
    assert output["financial_api"]["conflicting_amounts_krw"] == {
        "api": "1",
        "document": "43972786132",
    }
    sheet = load_workbook(tmp_path / "result.xlsx").worksheets[0]
    assert sheet["B3"].value is None
    assert "대한약품" not in [cell.value for row in sheet for cell in row]


@pytest.mark.parametrize("minimum", ["0", "999999999999999999"])
def test_saved_api_without_numeric_scope_proof_is_not_exported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minimum: str
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    (tmp_path / "source.zip").write_bytes(
        packed(main_bytes().replace("현금및현금성자산".encode(), "미지원현금".encode()))
    )
    for option in ("--viewer-main", "--viewer-section"):
        i = args.index(option)
        del args[i : i + 2]
    args[args.index("--minimum-krw") + 1] = minimum
    args += ["--financial-api-json", str(FIXTURE / "023910-OFS.json"), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 2
    output = json.loads((tmp_path / "result.json").read_text())
    assert output["amount_krw"] is None
    assert output["financial_api"]["review_reason"] == "saved_api_scope_not_verified"
    assert output["financial_api"]["path"] == "needs_review"
    assert load_workbook(tmp_path / "result.xlsx").worksheets[0]["B3"].value is None


def test_saved_api_viewer_can_supply_missing_numeric_scope_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, tmp_path / "result.json")
    (tmp_path / "source.zip").write_bytes(
        packed(main_bytes().replace("현금및현금성자산".encode(), "미지원현금".encode()))
    )
    args += ["--financial-api-json", str(FIXTURE / "023910-OFS.json"), "--business-year", "2025"]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    output = json.loads((tmp_path / "result.json").read_text())
    assert output["amount_krw"] == "43972786132"
    assert output["table_link"]["status"] == "verified_table_section"
    assert output["financial_api"]["document_amount_check"] == "unavailable"
