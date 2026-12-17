"""Synthetic saved batches. The current BS reports 700 won and the threshold is 600."""

import hashlib
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from scripts.export_cash_run_review import export_cash_run_review
from tests.cash.verification.test_cash_statement_comparison import DART_CLOSING, IFRS_CASH
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling, _run_inputs

REASON = "cash_statement_amount_mismatch"


def _archive(receipt: str, xml: bytes) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as target:
        target.writestr(receipt + ".xml", xml)
    return output.getvalue()


def _with_closing_cash(monkeypatch: pytest.MonkeyPatch, amount: int) -> None:
    fetch = WithNoFiling.fetch

    def documents(source: WithNoFiling, endpoint: str, params: dict[str, str]) -> bytes:
        original = fetch(source, endpoint, params)
        receipt = source.receipt(2)
        if endpoint != "document.xml" or params["rcept_no"] != receipt:
            return original
        with ZipFile(BytesIO(original)) as archive:
            xml = archive.read(receipt + ".xml").decode()
        year = source.today.year - 1
        attributes = (
            f'ACONTEXT="CFY{year}eFY_ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis_'
            'ifrs-full_SeparateMember" ADECIMAL="0" ANEGATED="N"'
        )
        balance = f'<TE ACODE="{IFRS_CASH}" {attributes}>700</TE>'
        flow = f"""<TABLE-GROUP ACLASS="{{XBRL}}CF_S"><TABLE><TR><TD>현금흐름표</TD></TR>
<TR><TD>제9기 {year}.01.01 부터 {year}.12.31 까지</TD></TR>
<TR><TD>(단위 : 원)</TD></TR></TABLE><TABLE><TR><TH></TH><TH>제9기</TH></TR>
<TR><TD>기말현금및현금성자산</TD><TE ACODE="{DART_CLOSING}" {attributes}>{amount}</TE></TR>
</TABLE></TABLE-GROUP>"""
        assert xml.count("<TD>700</TD>") == 1
        xml = xml.replace("<TD>700</TD>", balance).replace("</BODY>", flow + "</BODY>")
        return _archive(receipt, xml.encode())

    monkeypatch.setattr(WithNoFiling, "fetch", documents)


def test_statement_conflict_remains_a_hold_in_saved_report_xlsx_and_dashboard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_closing_cash(monkeypatch, 599)
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    held = json.loads((data.first / "slice.json").read_text())["companies"][0]
    assert held["status"] == "needs_review" and held["reason"] == REASON
    selected = held["query_result"]["selected_report"]
    assert selected["amount_krw"] is None and selected["failure"] == REASON
    comparison = selected["statement_comparison"]
    assert comparison["status"] == "mismatch"
    assert comparison["balance_sheet"]["amount_krw"] == "700"
    assert comparison["cash_flow"]["amount_krw"] == "599"
    assert comparison["difference_krw"] == "101"

    output = tmp_path / "assembled"
    assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    survey = json.loads((output / "report.json").read_text())["survey"]
    assert survey["companies"][1] == held
    assert survey["counts"]["document_match"] == survey["counts"]["needs_review"] == 1
    book = load_workbook(output / "matches.xlsx")
    try:
        matches, review = book.worksheets
        assert (
            matches.max_row == 3 and matches["A3"].value == survey["companies"][0]["current_name"]
        )
        assert review["A3"].value == held["current_name"] and review["B3"].value == "확인 필요"
    finally:
        book.close()
    exported = tmp_path / "saved.json"
    export_cash_run_review(output, exported)
    for path in (output / "cash-review.json", exported):
        row = json.loads(path.read_text())["survey"]["companies"][1]
        assert row["status"] == "needs_review" and row["review_reason"] == REASON
        assert "query_result" not in row and "amount_krw" not in row


def test_hold_replays_the_original_even_if_forged_amount_and_difference_add_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_closing_cash(monkeypatch, 599)
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    path = data.first / "slice.json"
    manifest = json.loads(path.read_text())
    report = manifest["companies"][0]["query_result"]["selected_report"]
    assert report["failure"] == REASON
    comparison = report["statement_comparison"]
    comparison["cash_flow"].update(amount_krw="598", raw_amount="598")
    comparison["difference_krw"] = "102"
    path.write_text(json.dumps(manifest))
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match="statement_evidence_mismatch"):
        assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    assert not output.exists()


def test_legacy_confirmed_row_must_still_agree_with_archived_closing_cash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_closing_cash(monkeypatch, 700)
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    path = data.first / "slice.json"
    manifest = json.loads(path.read_text())
    result = manifest["companies"][0]["query_result"]
    report = result["selected_report"]
    report.pop("statement_comparison", None)
    path.write_text(json.dumps(manifest))
    assemble_cash_evaluation(
        data.root, data.pin, data.history_start, (data.first,), tmp_path / "ok"
    )

    # Keep the 700-won BS, viewer and workbook. Change only CF and refresh all saved hashes.
    progress_path = data.first / "progress.json"
    progress = json.loads(progress_path.read_text())
    request = next(r for r in progress["requests"] if r.get("endpoint") == "document.xml")
    source = data.first / request["file"]
    receipt = report["receipt"]
    with ZipFile(source) as archive:
        xml = archive.read(receipt + ".xml")
    balance, flow = xml.split(b"{XBRL}CF_S")
    assert flow.count(b">700</TE>") == 1
    xml = balance + b"{XBRL}CF_S" + flow.replace(b">700</TE>", b">599</TE>")
    payload = _archive(receipt, xml)
    source.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    request.update(sha256=digest, bytes=len(payload))
    progress_path.write_text(json.dumps(progress))
    for key in ("input_archives", "sources"):
        result[key][0]["archive_sha256"] = digest
    report["document_sha256"] = hashlib.sha256(xml).hexdigest()
    path.write_text(json.dumps(manifest))
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match="statement_evidence_mismatch"):
        assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    assert not output.exists()


def test_saving_a_match_with_conflicting_statement_evidence_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    path = data.root / "report.json"
    report = json.loads(path.read_text())
    selected = report["survey"]["companies"][0]["query_result"]["selected_report"]
    selected["statement_comparison"] = {"status": "mismatch", "difference_krw": "101"}
    path.write_text(json.dumps(report))
    output = tmp_path / "rejected.json"
    with pytest.raises(ValueError, match="cash_review_amount_mismatch"):
        export_cash_run_review(data.root, output)
    assert not output.exists()


@pytest.mark.parametrize("digest", [None, "not-a-digest"])
def test_matching_cells_without_a_valid_document_fingerprint_cannot_be_exported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, digest: str | None
) -> None:
    _with_closing_cash(monkeypatch, 700)
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    folder = tmp_path / "assembled"
    assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), folder)
    path = folder / "report.json"
    payload = json.loads(path.read_text())
    report = payload["survey"]["companies"][1]["query_result"]["selected_report"]
    pair = report["statement_comparison"]
    assert pair["status"] == "matched"
    for row in (report, pair["balance_sheet"], pair["cash_flow"]):
        row["document_sha256"] = digest
    path.write_text(json.dumps(payload))
    output = tmp_path / "rejected.json"
    with pytest.raises(ValueError, match="cash_review_amount_mismatch"):
        export_cash_run_review(folder, output)
    assert not output.exists()
