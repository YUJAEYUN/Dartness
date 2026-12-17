"""Offline consistency checks using the synthetic 700 KRW filing and API response."""

import json
import os
from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness import universe_cash_runner as runner
from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from scripts.export_cash_run_review import export_cash_run_review
from tests.cash.test_cash_checkpoint import ThreeCompanies
from tests.cash.workflows.test_checkpoint_runner import configure
from tests.cash.workflows.test_intake_cash_execution import intake


def _save_run(
    root: Path, monkeypatch: pytest.MonkeyPatch, *, minimum: str = "600", api: bool = False
) -> date:
    source = ThreeCompanies()
    history_start = configure(monkeypatch, source, root)
    config = json.loads(os.environ["UNIVERSE_CASH_CONFIG"])
    config["intake"] = json.loads(intake(minimum=minimum))
    if api:
        config["execution"]["financial_api_business_year"] = str(source.today.year - 1)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", json.dumps(config))
    assert runner.main() == 0
    return history_start


@pytest.mark.parametrize("action", ["assemble", "export"])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("minimum_krw", "900"),
        ("scope", "consolidated"),
        ("max_age_months", 0),
        ("mode", "as_of"),
        ("query_minimum", "900"),
        ("currency", "USD"),
    ],
)
def test_saved_run_rejects_conflicting_conditions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str, field: str, value: str | int
) -> None:
    root = tmp_path / "root"
    history_start = _save_run(root, monkeypatch)
    path = root / "report.json"
    report = json.loads(path.read_text())
    result = report["survey"]["companies"][0]["query_result"]
    assert result["status"] == "document_match"
    if field == "query_minimum":
        result["minimum_krw"] = value
    elif field == "currency":
        result["selected_report"]["currency"] = value
    else:
        report["intake"]["conditions"][field]["value"] = value
    path.write_text(json.dumps(report))

    output = tmp_path / ("combined" if action == "assemble" else "review.json")
    with pytest.raises(ValueError, match="mismatch"):
        if action == "assemble":
            assemble_cash_evaluation(
                root, report["checkpoint"]["sha256"], history_start, (), output
            )
        else:
            export_cash_run_review(root, output)
    assert not output.exists()


def test_saved_api_review_rejects_conflicting_document_amount_before_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    _save_run(root, monkeypatch, api=True)
    export_cash_run_review(root, tmp_path / "before.json")
    path = root / "report.json"
    report = json.loads(path.read_text())
    selected = report["survey"]["companies"][0]["query_result"]["selected_report"]
    document = selected["document_amount"]
    assert (document["raw_amount"], document["unit"], selected["amount_krw"]) == (
        "700",
        "원",
        "700",
    )
    document["amount_krw"] = "900"
    path.write_text(json.dumps(report))
    output = tmp_path / "conflict.json"
    with pytest.raises(ValueError, match="mismatch"):
        export_cash_run_review(root, output)
    assert not output.exists()


def test_assembly_preserves_exact_minimum_just_above_disclosed_amount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    history_start = _save_run(root, monkeypatch, minimum="700.00000000000000000000000001")
    report = json.loads((root / "report.json").read_text())
    output = tmp_path / "combined"
    assemble_cash_evaluation(root, report["checkpoint"]["sha256"], history_start, (), output)
    book = load_workbook(output / "matches.xlsx")
    try:
        heading = book["현금 조건 조회"]["A1"].value
        assert "0.0000070000000000000000000000000001억원 이상" in heading
    finally:
        book.close()
    review = tmp_path / "review.json"
    export_cash_run_review(output, review)
    assert json.loads(review.read_text())["survey"]["counts"]["document_non_match"] == 1


def test_saved_api_review_retains_the_original_won_amount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    _save_run(root, monkeypatch, api=True)
    output = tmp_path / "review.json"
    export_cash_run_review(root, output)
    company = json.loads(output.read_text())["survey"]["companies"][0]
    document = company["query_result"]["selected_report"]["document_amount"]
    assert document == {"raw_amount": "700", "unit": "원", "amount_krw": "700"}


@pytest.mark.parametrize(("field", "value"), [("scope", "consolidated"), ("max_age_months", 0)])
def test_review_checks_the_row_even_without_an_intake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: str | int
) -> None:
    root = tmp_path / "root"
    _save_run(root, monkeypatch)
    path = root / "report.json"
    report = json.loads(path.read_text())
    del report["intake"]
    path.write_text(json.dumps(report))
    export_cash_run_review(root, tmp_path / "before.json")
    report["survey"][field] = value
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="mismatch"):
        export_cash_run_review(root, tmp_path / "invalid.json")


def test_assembly_checks_the_original_workbook_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    history_start = _save_run(root, monkeypatch)
    report = json.loads((root / "report.json").read_text())
    path = root / "matches.xlsx"
    book = load_workbook(path)
    try:
        title = book["현금 조건 조회"]["A1"]
        assert "0.000006억원" in title.value
        title.value = title.value.replace("0.000006억원", "0.000009억원")
        book.save(path)
    finally:
        book.close()
    with pytest.raises(ValueError, match="mismatch"):
        assemble_cash_evaluation(
            root, report["checkpoint"]["sha256"], history_start, (), tmp_path / "invalid"
        )


@pytest.mark.parametrize(
    "field",
    [
        "financial_api",
        "table_link",
        "viewer_conflict",
        "reason",
        "review_reason",
        "path",
        "difference_krw",
    ],
)
def test_saved_conflict_cannot_be_projected_as_a_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    root = tmp_path / "root"
    _save_run(root, monkeypatch)
    path = root / "report.json"
    report = json.loads(path.read_text())
    result = report["survey"]["companies"][0]["query_result"]
    selected = result["selected_report"]
    if field in ("reason", "review_reason"):
        report["survey"]["companies"][0][field] = "document_viewer_amount_mismatch"
    elif field in ("path", "difference_krw"):
        result["financial_api"] = {field: "needs_review" if field == "path" else "101"}
    elif field == "financial_api":
        result[field] = {"review_reason": "api_viewer_amount_mismatch"}
    elif field == "table_link":
        selected[field]["failure"] = "document_viewer_amount_mismatch"
    else:
        selected[field] = {"document_krw": "700", "viewer_krw": "500", "difference_krw": "200"}
    path.write_text(json.dumps(report))
    output = tmp_path / "conflicting.json"
    with pytest.raises(ValueError, match="mismatch"):
        export_cash_run_review(root, output)
    assert not output.exists()
