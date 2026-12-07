"""Synthetic command/remote-claim wiring; no DART or GitHub mutations."""

import json
import os
import urllib.request
from pathlib import Path
from typing import Self
from urllib.request import Request

import pytest
from test_cash_checkpoint import ThreeCompanies
from test_intake_cash_execution import intake, settings

from dartness import universe_cash_runner as runner
from dartness.cash.checkpoint import CheckpointError
from dartness.cash.workflows.survey import write_cash_survey_workbook


def configure(
    monkeypatch: pytest.MonkeyPatch,
    source: ThreeCompanies,
    output: Path,
    *,
    pin: str | None = None,
    reuse: Path | None = None,
) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("OUTPUT_DIR", str(output))
    monkeypatch.setenv("HISTORY_START", source.today.replace(day=1).isoformat())
    monkeypatch.setenv(
        "UNIVERSE_CASH_CONFIG",
        json.dumps(
            {
                "intake": json.loads(intake()),
                "execution": json.loads(settings(checkpoint={"resume_sha256": pin} if pin else {})),
            }
        ),
    )
    if reuse is not None:
        monkeypatch.setenv("REUSE_DIR", str(reuse))
    else:
        monkeypatch.delenv("REUSE_DIR", raising=False)
    monkeypatch.setattr(
        runner, "fetch_bytes", lambda endpoint, params, key: source.fetch(endpoint, params)
    )
    monkeypatch.setattr(runner, "fetch_dart_viewer", source.web)


def test_runner_resumes_sources_and_cumulative_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    previous = None
    pin = None
    for index in range(3):
        output = tmp_path / str(index)
        configure(monkeypatch, source, output, pin=pin, reuse=previous)
        assert runner.main() == 0
        report = json.loads((output / "report.json").read_text())
        pin = report["checkpoint"]["sha256"]
        assert report["survey"]["counts"]["document_match"] == index + 1
        assert report["survey"]["counts"]["not_processed"] == 2 - index
        assert report["checkpoint"]["api_reserved_total"] == 6 + 2 * index
        if index:
            assert report["checkpoint"]["api_reserved_this_attempt"] == 2
        assert (output / "matches.xlsx").exists()
        assert "A" * 40 not in (output / "checkpoint" / "checkpoint.json").read_text()
        previous = output
    assert len([e for e, _ in source.calls if e == "document.xml"]) == 3


def test_interrupt_records_last_receipt_and_keeps_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    parent = tmp_path / "interrupted"
    configure(monkeypatch, source, parent)
    original = write_cash_survey_workbook

    def interrupted(result: object, path: Path) -> None:
        raise KeyboardInterrupt()

    monkeypatch.setattr(runner, "write_cash_survey_workbook", interrupted)
    assert runner.main() == 130
    progress = json.loads((parent / "progress.json").read_text())
    assert progress["status"] == "interrupted"
    pin = progress["checkpoint"]["sha256"]
    monkeypatch.setattr(runner, "write_cash_survey_workbook", original)
    configure(monkeypatch, source, tmp_path / "next", pin=pin, reuse=parent)
    assert runner.main() == 0
    report = json.loads((tmp_path / "next" / "report.json").read_text())
    assert report["survey"]["counts"]["document_match"] == 2


def test_wrong_pin_or_query_spends_no_new_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    parent = tmp_path / "parent"
    configure(monkeypatch, source, parent)
    assert runner.main() == 0
    configure(monkeypatch, source, tmp_path / "wrong", pin="0" * 64, reuse=parent)
    before = len(source.calls)
    assert runner.main() == 1
    assert len(source.calls) == before
    assert not (parent / "checkpoint" / "consumed.json").exists()


def test_github_parent_claim_is_atomic_even_for_identical_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/Dartness")
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-test-token")
    claimed = set()

    class Response:
        status = 201

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    def create(request: Request, timeout: int) -> Response:
        assert request.full_url == "https://api.github.com/repos/example/Dartness/git/refs"
        assert isinstance(request.data, bytes) and timeout == 30
        data = json.loads(request.data)
        assert data["sha"] == "a" * 40
        assert data["ref"] == "refs/tags/dartness-checkpoint-parent/" + "1" * 64
        if data["ref"] in claimed:
            raise OSError("422 duplicate reference")
        claimed.add(data["ref"])
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", create)
    runner.claim_checkpoint_parent("1" * 64)
    with pytest.raises(CheckpointError, match="remote_claim_rejected"):
        runner.claim_checkpoint_parent("1" * 64)
    assert len(claimed) == 1


def test_github_resume_uses_coordinator_before_dart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    parent = tmp_path / "parent"
    configure(monkeypatch, source, parent)
    assert runner.main() == 0
    pin = json.loads((parent / "report.json").read_text())["checkpoint"]["sha256"]
    configure(monkeypatch, source, tmp_path / "child", pin=pin, reuse=parent)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    before = len(source.calls)

    def rejected(value: str) -> None:
        assert value == pin
        raise CheckpointError("remote_claim_test_rejected")

    monkeypatch.setattr(runner, "claim_checkpoint_parent", rejected)
    assert runner.main() == 1
    assert len(source.calls) == before
    assert os.environ["GITHUB_ACTIONS"] == "true"
