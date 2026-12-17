"""Real annual development response, plus tampered copies. No service call."""

import hashlib
import json
from pathlib import Path

import pytest

from dartness.cash.contract import FINANCIAL_API_ENDPOINT
from scripts.prepare_cash_filings import prepare_filings
from tests.cash.workflows.test_cash_financial_api import ORIGIN, RAW
from tests.cash.workflows.test_cash_report import D

PARAMETERS = {"corp_code": D.corp_code, "bsns_year": "2025", "reprt_code": "11011", "fs_div": "OFS"}


def _saved(
    folder: Path,
    payload: bytes,
    changes: dict[str, object] | None = None,
) -> tuple[Path, str]:
    file = "raw/api-12-fnlttSinglAcntAll.json"
    (folder / "raw").mkdir()
    (folder / file).write_bytes(payload)
    item = {
        "endpoint": FINANCIAL_API_ENDPOINT,
        "parameters": PARAMETERS,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
        "file": file,
    }
    record = folder / "requests.json"
    record.write_text(
        json.dumps({"requests": [{"endpoint": "company.json"}, item | (changes or {})]})
    )
    return record, hashlib.sha256(record.read_bytes()).hexdigest()


def test_context_only_reuses_identity_never_a_balance(tmp_path: Path) -> None:
    assert hashlib.sha256(RAW).hexdigest() == ORIGIN["sha256"]
    path, pin = _saved(tmp_path, RAW)
    assert prepare_filings(path, pin) == {
        "financial_api_filings": [
            {
                "corp_code": D.corp_code,
                "rcept_no": D.receipt,
                "bsns_year": "2025",
                "reprt_code": "11011",
            }
        ]
    }
    with pytest.raises(ValueError):
        prepare_filings(path, "f" * 64)


@pytest.mark.parametrize("change", ["hash", "path", "year", "other_receipt", "scope", "extra"])
def test_invalid_evidence_is_not_a_year_source(tmp_path: Path, change: str) -> None:
    data = json.loads(RAW)
    changes: dict[str, object] = {}
    if change == "hash":
        changes["sha256"] = "a" * 64
    elif change == "path":
        changes["file"] = "../input.json"
    elif change == "year":
        changes["parameters"] = dict(PARAMETERS, bsns_year="2026")
    elif change == "scope":
        data["list"][-1]["fs_div"] = "CFS"
    elif change == "extra":
        changes["parameters"] = dict(PARAMETERS, unknown="unexpected")
    else:
        data["list"][-1]["rcept_no"] = "20250101000001"
    with pytest.raises(ValueError):
        prepare_filings(*_saved(tmp_path, json.dumps(data).encode(), changes))


def test_an_empty_response_cannot_establish_a_year(tmp_path: Path) -> None:
    assert prepare_filings(*_saved(tmp_path, b'{"status":"013"}')) == {}
