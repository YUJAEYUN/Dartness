"""Offline root and slice. The synthetic annual statement has 700 won at year end."""

import json
from datetime import date
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import fact, instance
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling, _run_inputs
from tests.evaluation.test_assembly_financial_api import _capture

_ENDPOINT = "fnlttXbrl.xml"


def _xbrl(code: str, year: int, amount: str) -> bytes:
    end = date(year, 12, 31)
    facts = fact(amount) + fact(amount, name="dart:CashAndCashEquivalentsAtEndOfPeriodCf")
    return archive({f"entity{code}_{end}.xbrl": instance(facts, corp_code=code, period_end=end)})


def _with_notice(monkeypatch: pytest.MonkeyPatch, second: str = "700") -> None:
    fetch = WithNoFiling.fetch

    def responses(source: WithNoFiling, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == _ENDPOINT:
            source.calls.append((endpoint, dict(params)))
            first = params["rcept_no"] == source.receipt(1)
            return _xbrl(
                "00000001" if first else "00000002",
                source.today.year - 1,
                "700" if first else second,
            )
        payload = fetch(source, endpoint, params)
        if endpoint != "list.json" or params["corp_code"] == "00000003":
            return payload
        listing = json.loads(payload)
        notice = {
            **listing["list"][0],
            "rcept_no": source.receipt(10 + int(params["corp_code"])),
            "report_nm": "해외증권거래소등에신고한사업보고서등의국내신고",
        }
        listing["list"].append(notice)
        listing["total_count"] = 2
        return json.dumps(listing).encode()

    monkeypatch.setattr(WithNoFiling, "fetch", responses)


@pytest.mark.parametrize("financial_api", [False, True])
def test_assembly_rechecks_both_root_and_slice_xbrl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, financial_api: bool
) -> None:
    _with_notice(monkeypatch)
    if financial_api:
        root, pin, start, part = _capture(tmp_path, monkeypatch, "matched")
    else:
        data = _run_inputs(tmp_path, monkeypatch, include_review=True)
        root, pin, start, part = data.root, data.pin, data.history_start, data.first
    output = tmp_path / "assembled"
    assemble_cash_evaluation(root, pin, start, (part,), output)
    survey = json.loads((output / "report.json").read_bytes())["survey"]
    assert survey["counts"]["document_match"] == 2
    for folder, entry in zip((root, part), survey["companies"][:2], strict=True):
        result = entry["query_result"]
        assert result["selected_report"]["amount_krw"] == "700"
        assert ("financial_api" in result) is financial_api
        (path,) = (folder / "raw").glob("api-*-fnlttXbrl.xml.zip")
        evidence = result["validity"]["xbrl"]
        assert evidence["receipt"] == result["selected_receipt"]
        assert evidence["report_code"] == "11011"
        assert evidence["archive_sha256"] == sha256(path.read_bytes()).hexdigest()


def test_assembly_rechecks_a_mismatch_without_a_selected_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_notice(monkeypatch, second="599")
    data = _run_inputs(tmp_path, monkeypatch, include_review=True)
    manifest = json.loads((data.first / "slice.json").read_bytes())
    held = manifest["companies"][0]
    assert held["status"] == "needs_review"
    assert held["query_result"]["selected_report"] is None
    output = tmp_path / "assembled"
    assemble_cash_evaluation(data.root, data.pin, data.history_start, (data.first,), output)
    assert json.loads((output / "report.json").read_bytes())["survey"]["companies"][1] == held

    held["query_result"]["validity"]["xbrl"]["status"] = "forged"
    (data.first / "slice.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(
            data.root, data.pin, data.history_start, (data.first,), tmp_path / "bad"
        )


@pytest.mark.parametrize("change", ["request", "receipt", "response", "audit", "erase"])
def test_assembly_requires_the_exact_xbrl_request_and_result_even_for_nonmatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    _with_notice(monkeypatch)
    data = _run_inputs(tmp_path, monkeypatch, include_review=False, minimum="701")
    part = data.first
    manifest = json.loads((part / "slice.json").read_bytes())
    entry = manifest["companies"][0]
    assert entry["status"] == "document_non_match"
    validity = entry["query_result"]["validity"]
    progress = json.loads((part / "progress.json").read_bytes())
    (call,) = [r for r in progress["requests"] if r.get("endpoint") == _ENDPOINT]
    if change == "request":
        call["parameters"]["reprt_code"] = "11014"
    elif change == "receipt":
        call["parameters"]["rcept_no"] = "20261201000000"
    elif change == "response":
        payload = _xbrl("00000002", data.execution_date.year - 1, "699")
        (part / call["file"]).write_bytes(payload)
        call.update(bytes=len(payload), sha256=sha256(payload).hexdigest())
        validity["xbrl"]["archive_sha256"] = call["sha256"]
    else:
        del validity["xbrl"]
        if change == "erase":
            manifest["api_requests"] -= 1
            manifest["batches"][0]["api_requests"] -= 1
            progress["requests"].remove(call)
            (part / call["file"]).unlink()
    (part / "progress.json").write_text(json.dumps(progress))
    (part / "slice.json").write_text(json.dumps(manifest))
    output = tmp_path / "rejected"
    with pytest.raises(ValueError):
        assemble_cash_evaluation(data.root, data.pin, data.history_start, (part,), output)
    assert not output.exists()


def test_rehashed_xbrl_with_identical_facts_must_match_the_root_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_notice(monkeypatch)
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    root = data.root
    progress = json.loads((root / "progress.json").read_bytes())
    (call,) = [r for r in progress["requests"] if r.get("endpoint") == _ENDPOINT]
    checkpoint = json.loads((root / "checkpoint/checkpoint.json").read_bytes())
    assert checkpoint["sources"]["00000001"]["xbrl"]["blob"] == call["sha256"]
    path = root / call["file"]
    with ZipFile(path, "a") as saved:
        saved.comment = b"changed archive"
    old_digest = call["sha256"]
    call.update(bytes=path.stat().st_size, sha256=sha256(path.read_bytes()).hexdigest())
    (root / "progress.json").write_text(json.dumps(progress))
    report = root / "report.json"
    report.write_text(report.read_text().replace(old_digest, call["sha256"]))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(root, data.pin, data.history_start, (), tmp_path / "bad")


def test_xbrl_mismatch_keeps_the_financial_api_evidence_on_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_notice(monkeypatch, second="599")
    root, pin, start, part = _capture(tmp_path, monkeypatch, "matched")
    manifest = json.loads((part / "slice.json").read_bytes())
    entry = manifest["companies"][0]
    assert entry["status"] == "needs_review"
    result = entry["query_result"]
    assert result["selected_report"] is None
    assert result["financial_api"]["document_amount_check"] == "matched"
    output = tmp_path / "assembled"
    assemble_cash_evaluation(root, pin, start, (part,), output)
    assert json.loads((output / "report.json").read_bytes())["survey"]["companies"][1] == entry

    del result["financial_api"]
    (part / "slice.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(root, pin, start, (part,), tmp_path / "bad")


def test_completed_slice_cannot_orphan_an_xbrl_response_by_removing_the_held_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_notice(monkeypatch, second="599")
    data = _run_inputs(tmp_path, monkeypatch, include_review=False)
    path = data.first / "slice.json"
    manifest = json.loads(path.read_bytes())
    held = manifest["companies"][0]
    assert held["status"] == "needs_review"
    assert "xbrl" in held["query_result"]["validity"]
    held["query_result"] = None
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        assemble_cash_evaluation(
            data.root, data.pin, data.history_start, (data.first,), tmp_path / "bad"
        )
