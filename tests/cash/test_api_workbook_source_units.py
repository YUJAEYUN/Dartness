"""Synthetic display scale regression; existing financial answer stays unchanged."""

import re
from dataclasses import replace
from pathlib import Path

import pytest
from openpyxl import load_workbook

from dartness.cash.contract import CashValue
from dartness.cash.result import CashReportResult
from dartness.cash.workbook import write_cash_report_workbook
from tests.cash.workflows.test_cash_financial_api import query
from tests.cash.workflows.test_cash_report import main_bytes, packed


def scaled_report() -> CashReportResult:
    # Change the selected native cell's display scale, preserving its exact KRW amount.
    raw = main_bytes().decode()
    raw = re.sub(r"단위\s*:\s*원", "단위:천원", raw)
    raw = raw.replace("43,972,786,132", "43,972,786.132")
    result, _ = query(archive=packed(raw.encode()))
    return result.report


def test_native_display_scale_and_api_units_are_separate_in_workbook(tmp_path: Path) -> None:
    result = scaled_report()
    assert isinstance(result.value, CashValue)
    assert result.value.raw_amount.unit == "원"
    assert result.value.amount_krw == 43972786132
    native = result.document_value
    assert native is not None and native.raw_amount.unit == "천원"
    assert native.amount_krw == result.value.amount_krw
    output = tmp_path / "matches.xlsx"
    write_cash_report_workbook(result, output)
    sheet = load_workbook(output).active
    assert sheet is not None and sheet["B3"].comment is not None
    note = sheet["B3"].comment.text
    assert "원문 숫자: 43,972,786.132\n적용 단위: 천원" in note
    assert "API 응답 숫자: 43972786132\nAPI 단위: 원" in note
    assert result.to_dict()["unit"] == "원"
    document_amount = result.to_dict()["document_amount"]
    assert isinstance(document_amount, dict) and document_amount["unit"] == "천원"


def test_missing_native_amount_is_labeled_api_instead_of_disclosure(tmp_path: Path) -> None:
    result, _ = query()
    legacy = replace(result.report, document_value=None)
    output = tmp_path / "matches.xlsx"
    write_cash_report_workbook(legacy, output)
    sheet = load_workbook(output).active
    assert sheet is not None and sheet["B3"].comment is not None
    note = sheet["B3"].comment.text
    assert "API 응답 숫자:" in note and "원문 숫자:" not in note


def test_native_display_evidence_cannot_be_taken_from_a_different_document() -> None:
    result, _ = query()
    native = result.report.document_value
    assert native is not None
    changed = replace(native, evidence=replace(native.evidence, document_sha256="0" * 64))
    with pytest.raises(ValueError, match="document_value_identity_or_amount_mismatch"):
        replace(result.report, document_value=changed)
