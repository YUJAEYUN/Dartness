"""Offline checks with synthetic annual balances and a modified JTC disclosure excerpt."""

import gzip
import hashlib
import json
import os
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from dartness import universe_cash_runner as runner
from dartness.cash.contract import FINANCIAL_API_ENDPOINT
from dartness.disclosures.section import find_balance_section
from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from tests.cash.extraction.test_issuer_krw_cash import (
    CHECKED_AT,
    FIXTURE,
    REPORT,
    packed,
    synthetic_history,
)
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_intake_cash_execution import intake
from tests.companies.test_listed_universe import archive, profile
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_assembly_statement_conflict import _archive


class _Sources(WithNoFiling):
    def __init__(self, case: str) -> None:
        super().__init__()
        self.case = case

    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        payload = super().fetch(endpoint, params)
        if (
            self.case == "root_amount"
            and endpoint == FINANCIAL_API_ENDPOINT
            and params["corp_code"] == "00000001"
        ):
            return payload.replace(b'"700"', b'"701"')
        if endpoint != FINANCIAL_API_ENDPOINT or params["corp_code"] != "00000002":
            return payload
        if self.case == "absent":
            return b'{"status":"013"}'
        result = json.loads(payload)
        if self.case == "amount":
            result["list"][0]["thstrm_amount"] = "701"
        if self.case == "receipt":
            result["list"][0]["rcept_no"] = self.receipt(1)
        return json.dumps(result).encode()

    def web(self, url: str) -> bytes:
        payload = super().web(url)
        return payload.replace(b">700<", b">699<") if self.case == "viewer" else payload


def _capture(
    folder: Path, monkeypatch: pytest.MonkeyPatch, case: str, *, minimum: str = "600"
) -> tuple[Path, str, date, Path]:
    source = _Sources(case)
    root, part = folder / "root", folder / "part"
    start = configure(monkeypatch, source, root)
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["intake"] = json.loads(intake(minimum=minimum, include_review=True))
    config["execution"].update(
        max_api_requests=None,
        max_web_requests=None,
        financial_api_filings=[
            {
                "corp_code": f"{i:08}",
                "rcept_no": source.receipt(i),
                "bsns_year": str(source.today.year - 1),
                "reprt_code": "11011",
            }
            for i in (1, 2)
        ],
    )
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    assert runner.main() == 0
    pin = json.loads((root / "report.json").read_bytes())["checkpoint"]["sha256"]
    config["slice"] = {"roster_sha256": pin, "start_index": 1, "max_batches": 1}
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    monkeypatch.setenv("OUTPUT_DIR", str(part))
    monkeypatch.setenv("REUSE_DIR", str(root))
    assert runner.main() == 0
    assert [p["corp_code"] for e, p in source.calls if e == FINANCIAL_API_ENDPOINT] == [
        "00000001",
        "00000002",
    ]
    return root, pin, start, part


@pytest.mark.parametrize(
    "case,reason",
    [
        ("matched", None),
        ("absent", None),
        ("amount", "api_document_amount_mismatch"),
        ("receipt", "financial_api_selected_source_mismatch"),
        ("viewer", "api_viewer_amount_mismatch"),
    ],
)
def test_assembly_replays_api_and_saved_filing_before_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, reason: str | None
) -> None:
    root, pin, start, part = _capture(tmp_path, monkeypatch, case)
    output = tmp_path / "assembled"
    assemble_cash_evaluation(root, pin, start, (part,), output)
    survey = json.loads((output / "report.json").read_bytes())["survey"]
    first, second, third = survey["companies"]
    assert first["query_result"]["financial_api"]["path"] == "financial_api"
    assert second["reason"] == reason and third["status"] == "not_processed"
    result = second["query_result"]
    api = result["financial_api"]
    assert result["selected_report"]["amount_krw"] == ("700" if reason is None else None)
    if reason:
        assert api["path"] == "needs_review" and second["status"] == "needs_review"
    elif case == "absent":
        assert api["fallback_reason"] == "api_no_data" and api["path"] == "document_fallback"
    else:
        assert api["path"] == "financial_api" and api["document_amount_check"] == "matched"
    book = load_workbook(output / "matches.xlsx")
    try:
        sheet = book.worksheets[0]
        assert sheet.max_row == (3 if reason else 4)
        assert "API 응답 숫자: 700" in sheet["B3"].comment.text
        if not reason:
            note = sheet["B4"].comment.text
            assert "원문 숫자: 700" in note
            assert ("API 응답 숫자: 700" in note) == (case == "matched")
    finally:
        book.close()


def test_assembly_keeps_issuer_reference_when_api_matches_krw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The JTC excerpt's original, rate and KRW reference are pinned in its origin.json.
    # The listing, body, API reply and lower threshold are synthetic.
    root = tmp_path / "root"
    source = _Sources("matched")
    source.today = CHECKED_AT.date()
    start = configure(monkeypatch, source, root)
    monkeypatch.setattr(runner, "_now", lambda: CHECKED_AT)
    filing = {
        "corp_code": REPORT.corp_code,
        "rcept_no": REPORT.receipt,
        "bsns_year": "2026",
        "reprt_code": "11012",
    }
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["intake"] = json.loads(intake(minimum="44000000000"))
    config["execution"].update(
        max_api_requests=None,
        max_web_requests=None,
        basis_by_corp={REPORT.corp_code: "separate"},
        financial_api_filings=[filing],
    )
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    body = f"""<span onclick="openCorpInfoNew('{REPORT.corp_code}', 'x')"></span>
<select id="family"><option value="rcpNo={REPORT.receipt}" title="반기보고서" selected>
{REPORT.filed_on:%Y.%m.%d} 반기보고서</option></select>""".encode()
    row = {
        **filing,
        "sj_div": "BS",
        "account_id": "ifrs-full_CashAndCashEquivalents",
        "account_nm": "현금및현금성자산",
        "currency": "KRW",
        "thstrm_amount": "44169231806",
    }
    excerpt = gzip.decompress((FIXTURE / "jtc-cash-excerpt.xml.gz").read_bytes()).decode()
    filed = REPORT.filed_on.strftime("%Y%m%d")
    companies = {
        REPORT.corp_code: (REPORT.corp_cls, REPORT.stock_code),
        "90000001": ("Y", "100001"),
        "90000002": ("N", "200002"),
    }
    responses = {
        "corpCode.xml": archive([(c, stock, filed) for c, (_, stock) in companies.items()]),
        "list.json": synthetic_history().responses[0].payload,
        "document.xml": packed(excerpt),
        FINANCIAL_API_ENDPOINT: json.dumps({"status": "000", "list": [row]}).encode(),
    }

    def fetch(endpoint: str, params: dict[str, str], key: str) -> bytes:
        if endpoint == "company.json":
            return profile(*companies[params["corp_code"]])
        if endpoint == "list.json" and not params["bgn_de"] <= filed <= params["end_de"]:
            return b'{"status":"013"}'
        return responses[endpoint]

    monkeypatch.setattr(runner, "fetch_bytes", fetch)
    monkeypatch.setattr(runner, "fetch_dart_viewer", lambda url: body)
    assert runner.main() == 0
    report = json.loads((root / "report.json").read_bytes())
    result = report["survey"]["companies"][0]["query_result"]
    assert result["financial_api"]["path"] == "financial_api"
    assert result["selected_report"]["amount_krw"] == "44169231806"
    output = tmp_path / "assembled"
    assemble_cash_evaluation(root, report["checkpoint"]["sha256"], start, (), output)
    book = load_workbook(output / "matches.xlsx")
    try:
        sheet = book.worksheets[0]
        assert "공시 원화 참고표" in sheet["C3"].value
        note = sheet["B3"].comment.text
        assert "공시 원화 참고표: 44,169,231,806원" in note
        assert "5,140,320,482엔" in note and "1엔당 8.5927원" in note
        assert "API 응답 숫자: 44169231806" in note
    finally:
        book.close()


@pytest.mark.parametrize("change", ["response", "params", "native", "intake", "audit", "note"])
def test_assembly_rejects_changed_evidence_even_after_local_rehash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    root, pin, start, part = _capture(tmp_path, monkeypatch, "matched")
    progress = json.loads((part / "progress.json").read_bytes())
    call = next(r for r in progress["requests"] if r.get("endpoint") == FINANCIAL_API_ENDPOINT)
    manifest = json.loads((part / "slice.json").read_bytes())
    result = manifest["companies"][0]["query_result"]
    if change == "response":
        path = part / call["file"]
        payload = path.read_bytes().replace(b'"700"', b'"701"')
        assert payload != path.read_bytes()
        path.write_bytes(payload)
        call["sha256"] = result["financial_api"]["response_sha256"] = hashlib.sha256(
            payload
        ).hexdigest()
    elif change == "params":
        call["parameters"]["fs_div"] = "CFS"
    elif change == "native":
        result["selected_report"]["document_amount"]["locator"] = "wrong cell"
    elif change == "intake":
        path = root / "report.json"
        report = json.loads(path.read_bytes())
        report["intake"]["execution_limits"]["financial_api_filings"].pop()
        path.write_text(json.dumps(report))
    elif change == "audit":
        result["financial_api"]["document_amount_check"] = "unavailable"
    else:
        batch = manifest["batches"][0]
        path = part / batch["workbook_file"]
        book = load_workbook(path)
        try:
            note = book.worksheets[0]["B3"].comment
            note.text = note.text.replace("API 응답 숫자: 700", "API 응답 숫자: 701")
            book.save(path)
        finally:
            book.close()
        batch["workbook_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (part / "progress.json").write_text(json.dumps(progress))
    (part / "slice.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(root, pin, start, (part,), tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_root_response_must_match_checkpoint_even_if_replayed_conflict_agrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, pin, start, part = _capture(tmp_path, monkeypatch, "root_amount")
    progress = json.loads((root / "progress.json").read_bytes())
    call = next(r for r in progress["requests"] if r.get("endpoint") == FINANCIAL_API_ENDPOINT)
    report = json.loads((root / "report.json").read_bytes())
    api = report["survey"]["companies"][0]["query_result"]["financial_api"]
    checkpoint = json.loads((root / "checkpoint/checkpoint.json").read_bytes())
    assert [item["blob"] for item in checkpoint["financial"].values()] == [call["sha256"]]
    assert api["conflicting_amounts_krw"] == {"api": "701", "document": "700"}

    # Both versions stay on hold, so the workbook remains valid for either conflict.
    path = root / call["file"]
    payload = path.read_bytes().replace(b'"701"', b'"702"')
    path.write_bytes(payload)
    call["sha256"] = api["response_sha256"] = hashlib.sha256(payload).hexdigest()
    api["conflicting_amounts_krw"]["api"] = "702"
    api["difference_krw"] = "2"
    (root / "progress.json").write_text(json.dumps(progress))
    (root / "report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="cash_assembly_financial_evidence_mismatch"):
        assemble_cash_evaluation(root, pin, start, (part,), tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_root_native_archive_must_match_checkpoint_even_if_replayed_conflict_agrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, pin, start, part = _capture(tmp_path, monkeypatch, "root_amount")
    progress = json.loads((root / "progress.json").read_bytes())
    call = next(r for r in progress["requests"] if r.get("endpoint") == "document.xml")
    report = json.loads((root / "report.json").read_bytes())
    result = report["survey"]["companies"][0]["query_result"]
    api = result["financial_api"]
    receipt = result["selected_receipt"]
    checkpoint = json.loads((root / "checkpoint/checkpoint.json").read_bytes())
    assert checkpoint["sources"]["00000001"]["reports"][0]["blob"] == call["sha256"]
    assert api["conflicting_amounts_krw"] == {"api": "701", "document": "700"}

    # Leave the API and original checkpoint intact. Rehash the altered native evidence.
    path = root / call["file"]
    with ZipFile(path) as document:
        xml = document.read(receipt + ".xml")
    assert xml.count(b">700<") == 1
    xml = xml.replace(b">700<", b">699<")
    payload = _archive(receipt, xml)
    path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    call.update(sha256=digest, bytes=len(payload))
    for key in ("input_archives", "sources"):
        result[key][0]["archive_sha256"] = digest
    section = find_balance_section(xml, "00000001", "standalone", report_code="11011")
    result["selected_report"].update(
        document_sha256=hashlib.sha256(xml).hexdigest(), section_sha256=section.sha256
    )
    api["conflicting_amounts_krw"]["document"] = "699"
    api["difference_krw"] = "2"
    (root / "progress.json").write_text(json.dumps(progress))
    (root / "report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(root, pin, start, (part,), tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_nonmatch_cannot_hide_required_check_by_deleting_response_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, pin, start, part = _capture(tmp_path, monkeypatch, "absent", minimum="701")
    manifest = json.loads((part / "slice.json").read_bytes())
    row = manifest["companies"][0]
    assert row["status"] == "document_non_match"
    del row["query_result"]["financial_api"]
    manifest["api_requests"] -= 1
    manifest["batches"][0]["api_requests"] -= 1
    progress = json.loads((part / "progress.json").read_bytes())
    call = progress["requests"].pop()
    assert call["endpoint"] == FINANCIAL_API_ENDPOINT
    (part / call["file"]).unlink()
    (part / "progress.json").write_text(json.dumps(progress))
    (part / "slice.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(root, pin, start, (part,), tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()
