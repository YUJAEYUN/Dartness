"""Synthetic annual BS_S current 700 won, prior 600. All network inputs are local."""

import json
import os
from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from dartness import universe_cash_runner as runner
from dartness.cash.contract import FINANCIAL_API_ENDPOINT
from dartness.cash.workbook import _save_cash_sheet
from scripts import assemble_cash_evaluation as assembly
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_intake_cash_execution import intake
from tests.cash.workflows.test_latest_period_scope import comparison_only
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_assembly_statement_conflict import _archive, _with_closing_cash
from tests.evaluation.test_assembly_xbrl import _with_notice


class _Sources(WithNoFiling):
    def __init__(self, case: str) -> None:
        super().__init__()
        self.case = case

    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000003":
            return ThreeCompanies.fetch(self, endpoint, params)
        payload = super().fetch(endpoint, params)
        if endpoint == FINANCIAL_API_ENDPOINT and params["corp_code"] == "00000002":
            return b'{"status":"013"}' if self.case == "absent" else payload
        if endpoint != "document.xml" or params["rcept_no"] != self.receipt(2):
            return payload
        if self.case == "prior":
            return comparison_only(payload, self.receipt(2), self.today.year - 1)
        if self.case == "unreadable_flow":
            with ZipFile(BytesIO(payload)) as saved:
                bs, cf = saved.read(self.receipt(2) + ".xml").split(b"{XBRL}CF_S")
            assert cf.count(b">700</TE>") == 1
            return _archive(self.receipt(2), bs + b"{XBRL}CF_S" + cf.replace(b">700<", b">-<"))
        return payload


def _capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, minimum: str
) -> tuple[Path, str, date]:
    if case in ("flow", "unreadable_flow"):
        _with_closing_cash(monkeypatch, 700)
    if case == "xbrl":
        _with_notice(monkeypatch)
    source = _Sources(case)
    root = tmp_path / "root"
    start = configure(monkeypatch, source, root)
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["intake"] = json.loads(intake(minimum=minimum, include_review=True))
    if case == "prior":
        config["intake"]["answers"]["max_age_months"] = 36
        start = date(source.today.year - 3, 1, 1)
        monkeypatch.setenv("HISTORY_START", start.isoformat())
    # Keep valid API corroboration at both ends of the roster. Vary only the middle route.
    bindings = (1, 2, 3) if case in ("prior", "api", "absent") else (1, 3)
    config["execution"].update(
        max_companies=3,
        max_api_requests=None,
        max_web_requests=None,
        financial_api_filings=[
            {
                "corp_code": f"{i:08}",
                "rcept_no": source.receipt(i),
                "bsns_year": str(source.today.year - 1),
                "reprt_code": "11011",
            }
            for i in bindings
        ],
    )
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    assert runner.main() == 0
    pin = json.loads((root / "report.json").read_bytes())["checkpoint"]["sha256"]
    return root, pin, start


@pytest.mark.parametrize("minimum", ["600", "601"])
def test_financial_routing_cannot_certify_a_prior_column_without_the_current_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minimum: str
) -> None:
    inputs = _capture(tmp_path, monkeypatch, "prior", minimum)
    regular = tmp_path / "regular"
    assembly.assemble_cash_evaluation(*inputs, (), regular)
    row = json.loads((regular / "report.json").read_bytes())["survey"]["companies"][1]
    assert row["status"] == ("document_match" if minimum == "600" else "document_non_match")
    assert row["query_result"]["selected_report"]["amount_krw"] == "600"
    assert row["query_result"]["run_scope"] == "captured_history_periodic_reports"
    output = tmp_path / "strict"
    with pytest.raises(ValueError, match="latest_selection_mismatch"):
        assembly.assemble_cash_evaluation(*inputs, (), output, require_complete=True)
    assert not output.exists()


@pytest.mark.parametrize("case", ["api", "flow", "xbrl"])
@pytest.mark.parametrize("minimum", ["700", "701"])
def test_additional_evidence_accepts_confirmed_matches_and_nonmatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, minimum: str
) -> None:
    inputs = _capture(tmp_path, monkeypatch, case, minimum)
    output = tmp_path / "m1"
    assembly.assemble_cash_evaluation(*inputs, (), output, require_complete=True, m1_evidence=True)
    report = json.loads((output / "report.json").read_bytes())
    assert report["assembly"]["additional_evidence_verified"] is True
    assert report["assembly"]["independent_financial_evaluation"] is False
    assert (
        report["survey"]["counts"]["document_match" if minimum == "700" else "document_non_match"]
        == 3
    )
    result = report["survey"]["companies"][1]["query_result"]
    if case == "api":
        assert result["financial_api"]["document_amount_check"] == "matched"
    elif case == "flow":
        assert result["selected_report"]["statement_comparison"]["status"] == "matched"
    else:
        assert result["validity"]["xbrl"]["status"] == "matched"


@pytest.mark.parametrize("case", ["plain", "absent", "unreadable_flow"])
@pytest.mark.parametrize("minimum", ["700", "701"])
def test_release_needs_more_than_a_decision_and_a_matching_viewer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, minimum: str
) -> None:
    inputs = _capture(tmp_path, monkeypatch, case, minimum)
    regular = tmp_path / "regular"
    assembly.assemble_cash_evaluation(*inputs, (), regular)
    row = json.loads((regular / "report.json").read_bytes())["survey"]["companies"][1]
    assert (
        row["query_result"]["selected_report"]["table_link"]["status"] == "verified_table_section"
    )
    assert row["status"] == ("document_match" if minimum == "700" else "document_non_match")
    output = tmp_path / "m1"
    with pytest.raises(ValueError, match="independent_evidence_required"):
        assembly.assemble_cash_evaluation(
            *inputs, (), output, require_complete=True, m1_evidence=True
        )
    assert not output.exists()


@pytest.mark.parametrize("viewer", [True, False])
def test_verified_native_statements_must_still_match_the_pinned_root_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, viewer: bool
) -> None:
    if not viewer:
        monkeypatch.setattr(WithNoFiling, "web", ThreeCompanies.web)
    root, pin, start = _capture(tmp_path, monkeypatch, "flow", "701")
    checkpoint = json.loads((root / "checkpoint/checkpoint.json").read_bytes())
    source = checkpoint["sources"]["00000002"]
    assert (source["table"] is not None) == viewer
    assembly.assemble_cash_evaluation(
        root, pin, start, (), tmp_path / "before", require_complete=True, m1_evidence=True
    )
    # The member, its cash values, and all mutable SHA references agree with each other.
    # Only the pinned checkpoint still identifies the original ZIP.
    original = source["reports"][0]["blob"]
    progress = json.loads((root / "progress.json").read_bytes())
    (request,) = [item for item in progress["requests"] if item.get("sha256") == original]
    path = root / request["file"]
    with ZipFile(path, "a") as saved:
        saved.comment = b"repacked"
    updated = sha256(path.read_bytes()).hexdigest()
    request.update(bytes=path.stat().st_size, sha256=updated)
    (root / "progress.json").write_text(json.dumps(progress))
    report = root / "report.json"
    report.write_text(report.read_text().replace(original, updated))
    output = tmp_path / "after"
    with pytest.raises(ValueError, match="financial_evidence_mismatch"):
        assembly.assemble_cash_evaluation(
            root, pin, start, (), output, require_complete=True, m1_evidence=True
        )
    assert not output.exists()


@pytest.mark.parametrize("damage", ["row", "column", "header_link", "amount", "wrong_link"])
def test_a_changed_or_hidden_final_sheet_never_leaves_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    inputs = _capture(tmp_path, monkeypatch, "api", "700")

    def damaged(book: Workbook, sheet: Worksheet, output: Path, *, wrap_header: bool) -> None:
        _save_cash_sheet(book, sheet, output, wrap_header=wrap_header)
        reopened = load_workbook(output)
        try:
            matches = reopened.worksheets[0]
            assert matches["A4"].hyperlink is not None
            if damage == "row":
                matches.row_dimensions[4].hidden = True
            elif damage == "column":
                matches.column_dimensions["B"].hidden = True
            elif damage == "header_link":
                matches["A1"].hyperlink = "https://example.org"
            elif damage == "amount":
                matches["B4"] = 0.000006
            else:
                matches["A4"].hyperlink.target = "https://example.org"
            reopened.save(output)
        finally:
            reopened.close()

    monkeypatch.setattr(assembly, "_save_cash_sheet", damaged)
    output = tmp_path / "strict"
    with pytest.raises(ValueError, match="workbook.*mismatch"):
        assembly.assemble_cash_evaluation(*inputs, (), output, require_complete=True)
    assert not output.exists()
