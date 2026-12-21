"""A completed company must retain the original XBRL response across restarts."""

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from dartness.cash.checkpoint import CashCheckpoint, CheckpointError
from dartness.cash.workflows.universe import collect_universe_cash
from tests.cash.test_cash_checkpoint import now
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling
from tests.evaluation.test_assembly_xbrl import _with_notice


@pytest.mark.parametrize("remove", [False, True])
def test_resume_validates_xbrl_before_any_new_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remove: bool
) -> None:
    _with_notice(monkeypatch)
    source = WithNoFiling()
    plan = replace(source.plan(), max_api_requests=None, max_web_requests=None)
    first = tmp_path / "first"
    with CashCheckpoint(first, plan, clock=now) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        digest = state.digest
    root = first / "checkpoint.json"
    parsed = json.loads(root.read_bytes())
    assert parsed["xbrl_recheck"] is True
    key = parsed["sources"]["00000001"].get("xbrl")
    assert key and key["receipt"] == source.receipt(1)
    seen = len(source.calls)
    if remove:
        del parsed["sources"]["00000001"]["xbrl"]
        root.write_text(json.dumps(parsed))
        digest = sha256(root.read_bytes()).hexdigest()
        with (
            pytest.raises(CheckpointError),
            CashCheckpoint(
                tmp_path / "bad", plan, clock=now, resume_from=first, expected_sha256=digest
            ),
        ):
            pytest.fail("A missing corroborating record must not silently downgrade the plan.")
        assert len(source.calls) == seen
        return
    with CashCheckpoint(
        tmp_path / "next", plan, clock=now, resume_from=first, expected_sha256=digest
    ) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.survey.counts["document_match"] == 2
        restored = result.survey.entries[0].result
        assert restored and restored.validity
        audit = restored.validity["xbrl"]
        assert isinstance(audit, dict) and audit["archive_sha256"] == key["blob"]
    downloads = [p["rcept_no"] for endpoint, p in source.calls if endpoint == "fnlttXbrl.xml"]
    assert downloads == [source.receipt(1), source.receipt(2)]
