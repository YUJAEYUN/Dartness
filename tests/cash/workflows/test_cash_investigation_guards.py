"""Modified synthetic filings and a saved pre-investigation financial API result."""

import json
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from dartness.cash.workflows.investigation import investigate_held_cash
from dartness.cash.workflows.latest import query_latest_cash
from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from tests.cash.verification.test_cash_statement_comparison import paired_report
from tests.cash.workflows.test_cash_filing_selection import latest
from tests.cash.workflows.test_cash_investigation import earlier, xbrl
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request
from tests.cash.workflows.test_latest_cash_cell_review import sample
from tests.disclosures.test_dart_collect import archive
from tests.disclosures.test_xbrl_facts import fact
from tests.evaluation.test_assembly_financial_api import _capture


def test_replay_accepts_pre_investigation_validity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, pin, start, part = _capture(tmp_path, monkeypatch, "matched")
    path = part / "slice.json"
    data = json.loads(path.read_bytes())
    validity = data["companies"][0]["query_result"]["validity"]
    for name in ("receipt", "period_end", "archive_sha256"):
        validity.pop(name, None)
    path.write_text(json.dumps(data))
    output = tmp_path / "assembled"
    assemble_cash_evaluation(root, pin, start, (part,), output)
    second = json.loads((output / "report.json").read_bytes())["survey"]["companies"][1]
    assert second["query_result"]["selected_report"]["amount_krw"] == "700"


@pytest.mark.parametrize("change", ["history", "input", "prior_correction"])
def test_unverified_filing_must_stop_before_xbrl_request(change: str) -> None:
    source, prior = sample(), earlier()
    withdrawn = replace(source.disclosure, remarks="철")
    held = latest(source, body(source))
    if change == "history":
        held = replace(held, history=history_for((withdrawn,)))
    elif change == "input":
        held = replace(held, inputs=(replace(source, disclosure=withdrawn),))
    else:
        corrected = replace(prior.disclosure, report_name="[기재정정]분기보고서 (2026.03)")
        prior = replace(prior, disclosure=corrected)
        held = query_latest_cash(
            request(None),
            CORP,
            "standalone",
            Decimal(50000000000),
            history_for((source.disclosure, corrected)),
            (source,),
            (body(source),),
            latest_period_only=True,
        )
    assert held.status == "needs_review" and held.validity

    def forbidden(*_: object) -> bytes:
        pytest.fail("unverified filing reached XBRL transport")

    with pytest.raises(ValueError):
        investigate_held_cash(
            held, forbidden, previous=prior if change == "prior_correction" else None
        )


def test_missing_balance_does_not_hide_conflicting_xbrl_closing() -> None:
    source = paired_report()
    held = latest(source, body(source))
    with ZipFile(BytesIO(xbrl(closing="117"))) as original:
        (name,) = original.namelist()
        raw = original.read(name)
    balance = fact("232751377").encode()
    assert raw.count(balance) == 1
    payload = archive({name: raw.replace(balance, b"")})
    audit = investigate_held_cash(held, lambda *_: payload)
    assert audit["current"]["balance"] is None and audit["current"]["closing"] == "117"
    assert audit["native_comparison"] == "mismatch"
    assert audit["comparison"] is None


def test_no_prior_evidence_cannot_imply_that_the_figures_changed() -> None:
    source = paired_report()
    held = latest(source, body(source))
    audit = investigate_held_cash(held, lambda *_: xbrl())
    assert audit["previous"] is None
    assert audit["comparison"] == {
        "unexplained": "1300023947",
        "repeats_closing": None,
        "repeats_activities": None,
    }


def test_serializing_a_hold_cannot_change_the_verified_archive() -> None:
    source = sample()
    held = latest(source, body(source))
    stored = held.to_dict()["validity"]
    assert isinstance(stored, dict)
    assert stored["receipt"] == source.disclosure.receipt
    stored["archive_sha256"] = "0" * 64
    assert held.validity and held.validity["archive_sha256"] != stored["archive_sha256"]
