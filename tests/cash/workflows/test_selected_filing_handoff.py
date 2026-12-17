"""Acceptance cases for carrying one selected disclosure into cash verification."""

import hashlib
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness import cash_report, filing_tools
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.disclosures.responses import read_archive
from tests.cash.workflows.test_latest_cash import synthetic
from tests.disclosures.test_dart_collect import KEY

SOURCE = synthetic(False)
FILING = SOURCE.disclosure
OTHER = synthetic(True)
MISSING_RECEIPT = "20260318009999"


def _forbidden(*args: object, **kwargs: object) -> bytes:
    pytest.fail("unexpected request after an invalid handoff")


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DART_API_KEY", KEY)
    monkeypatch.setattr(filing_tools, "fetch_bytes", _forbidden)
    monkeypatch.setattr(cash_report, "fetch_bytes", _forbidden)
    monkeypatch.setattr(cash_report, "fetch_dart_viewer", _forbidden)


@pytest.fixture
def listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    original_listing = json.dumps(
        {
            "status": "000",
            "page_no": 1,
            "page_count": 100,
            "total_count": 1,
            "total_page": 1,
            "list": [
                {
                    "corp_code": FILING.corp_code,
                    "corp_name": FILING.corp_name,
                    "corp_cls": FILING.corp_cls,
                    "report_nm": FILING.report_name,
                    "rcept_dt": "20260318",
                    "rcept_no": FILING.receipt,
                },
            ],
        }
    ).encode()

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        assert endpoint == "list.json" and params["corp_code"] == FILING.corp_code
        return original_listing

    with monkeypatch.context() as patch:
        patch.setattr(filing_tools, "fetch_bytes", fetch)
        assert (
            filing_tools.main(
                [
                    "list",
                    "--corp-code",
                    FILING.corp_code,
                    "--start",
                    "2026-03-01",
                    "--end",
                    "2026-03-31",
                    "--max-requests",
                    "1",
                    "--output",
                    str(tmp_path / "list"),
                ]
            )
            == 0
        )
    return tmp_path / "list/manifest.json"


def _document(listed: Path, directory: Path, receipt: str = FILING.receipt) -> list[str]:
    return [
        "document",
        "--list-manifest",
        str(listed),
        "--receipt",
        receipt,
        "--output",
        str(directory),
    ]


@pytest.fixture
def selected(listed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    calls = []

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        calls.append((endpoint, params))
        return SOURCE.archive

    with monkeypatch.context() as patch:
        patch.setattr(filing_tools, "fetch_bytes", fetch)
        assert filing_tools.main(_document(listed, tmp_path / "document")) == 0
    assert calls == [("document.xml", {"rcept_no": FILING.receipt})]
    return tmp_path / "document/manifest.json"


def _cash(manifest: Path, output: Path, monkeypatch: pytest.MonkeyPatch, *extra: str) -> int:
    monkeypatch.setattr(
        "sys.argv",
        [
            "cash_report",
            "--document-manifest",
            str(manifest),
            "--as-of",
            "2025-12-31",
            "--basis",
            "separate",
            "--minimum-krw",
            "700",
            "--checked-at",
            "2026-11-26T02:00:00+00:00",
            "--output",
            str(output),
            *extra,
        ],
    )
    return cash_report.main()


def test_selected_filing_flows_to_exact_threshold_and_workbook(
    selected: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(url: str) -> bytes:
        assert url == FILING.source_url
        raise ValueError("saved_viewer_not_in_fixture")

    monkeypatch.setattr(cash_report, "fetch_dart_viewer", unavailable)
    output = tmp_path / "cash.json"
    assert _cash(selected, output, monkeypatch) == 0
    result = json.loads(output.read_text())
    assert result["status"] == "document_match"
    assert result["corp_code"] == FILING.corp_code and result["receipt"] == FILING.receipt
    assert result["published_on"] == "2026-03-18" and result["actual_as_of"] == "2025-12-31"
    assert result["basis"] == "separate" and result["amount_krw"] == "700"
    assert not result["latest_correction_verified"]
    workbook = load_workbook(output.with_suffix(".xlsx"))
    assert workbook.active is not None
    company = workbook.active["A3"]
    assert company.value == FILING.corp_name and company.hyperlink is None
    assert "근거 위치 확인 필요" in workbook.active["B3"].comment.text
    assert result["source_url"] == FILING.source_url
    workbook.close()


def test_receipt_outside_list_never_requests_original(
    listed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    target = tmp_path / "unlisted"
    assert filing_tools.main(_document(listed, target, MISSING_RECEIPT)) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["reason"] == "selected_receipt_not_in_list" and result["attempts"] == 0
    assert not target.exists()


@pytest.mark.parametrize("change", ["summary", "raw_response"])
def test_modified_list_is_rejected_before_fetch(
    listed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    capsys.readouterr()
    manifest = json.loads(listed.read_text())
    if change == "summary":
        manifest["items"][0]["corp_name"] = "다른 회사"
        listed.write_text(json.dumps(manifest))
    else:
        raw = listed.parent / manifest["responses"][0]["file"]
        raw.write_bytes(raw.read_bytes() + b" ")
    assert filing_tools.main(_document(listed, tmp_path / "invalid-list")) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["reason"] == "invalid_listing_bundle" and result["attempts"] == 0


def _replace_archive(manifest: Path, source: StoredCashReport, *, rehash: bool) -> None:
    (manifest.parent / FILING.receipt / "document.zip").write_bytes(source.archive)
    if rehash:
        bundle = json.loads(manifest.read_text())
        record = bundle["reports"][0]
        record["archive_sha256"] = hashlib.sha256(source.archive).hexdigest()
        record["documents"] = [
            {"name": name, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
            for name, payload in read_archive(source.archive).items()
        ]
        manifest.write_text(json.dumps(bundle))


@pytest.mark.parametrize("change", ["receipt", "metadata", "archive", "rehashed_archive"])
def test_mixed_original_stops_before_financial_request_and_workbook(
    selected: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    if change in {"receipt", "metadata"}:
        manifest = json.loads(selected.read_text())
        if change == "receipt":
            manifest["reports"][0]["receipt"] = OTHER.disclosure.receipt
        else:
            manifest["selected_filing"]["corp_name"] = "다른 회사"
        selected.write_text(json.dumps(manifest))
    else:
        _replace_archive(selected, OTHER, rehash=change == "rehashed_archive")
    output = tmp_path / "cash.json"
    assert _cash(selected, output, monkeypatch, "--financial-api", "--business-year", "2025") == 2
    assert json.loads(output.read_text()) == {
        "status": "needs_review",
        "failure": "filing_handoff_invalid",
        "amount_krw": None,
    }
    assert not output.with_suffix(".xlsx").exists()


def test_manifest_mode_rejects_manual_metadata_and_keeps_existing_output(
    selected: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "cash.json"
    with pytest.raises(SystemExit, match="2"):
        _cash(selected, output, monkeypatch, "--receipt", FILING.receipt)
    assert not output.exists()
    workbook = output.with_suffix(".xlsx")
    workbook.write_bytes(b"previous result")
    with pytest.raises(SystemExit, match="2"):
        _cash(selected, output, monkeypatch)
    assert not output.exists() and workbook.read_bytes() == b"previous result"
