"""Request and filing-window regressions; the provider is never contacted."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from dartness import universe_cash_runner
from dartness.cash.workflows.intake import prepare_intake_execution
from dartness.query.intake import evaluate_intake, load_intake
from tests.cash.workflows.test_intake_cash_execution import intake, settings
from tests.query.test_query_intake_cli import invoke

NOW = datetime(2026, 12, 4, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("user_request", "quote"),
    [
        ("현금이 아닌 자산 500억 원 이상 찾아줘", "현금"),
        ("현금및예치금 500억 원 이상 찾아줘", "현금"),
        ("자산 500억 원 이상 찾아줘", "자산"),
    ],
)
def test_cash_requires_positive_evidence_in_the_original_request(
    user_request: str, quote: str
) -> None:
    data = json.loads(intake(minimum="50000000000"))
    data["request"] = user_request
    data["extracted"]["query_type"]["quote"] = quote
    data["extracted"]["minimum_krw"]["quote"] = "500억 원"

    result = evaluate_intake(load_intake(json.dumps(data)), NOW)
    assert result.status == "blocked" and result.conditions is None
    assert result.reason == "cash_query_intent_needs_clarification"


def test_supported_spaced_cash_label_and_explicit_later_choice_are_preserved() -> None:
    data = json.loads(intake())
    data["request"] = "현금 및 현금성자산이 600원 이상인 회사를 찾아줘"
    data["extracted"]["query_type"]["quote"] = "현금 및 현금성자산"
    result = evaluate_intake(load_intake(json.dumps(data)), NOW)
    assert result.status == "conditions_complete" and result.conditions is not None
    assert result.conditions.scope == "standalone"

    data["request"] = "600원 이상인 회사를 찾아줘"
    del data["extracted"]["query_type"]
    data["answers"]["query_type"] = "cash"
    clarified = evaluate_intake(load_intake(json.dumps(data)), NOW)
    assert clarified.status == "conditions_complete"
    assert ("query_type", "cash", "user_selection") in clarified.summary


def test_narrowed_history_cannot_be_added_to_a_confirmed_plan() -> None:
    confirmed = prepare_intake_execution(intake(), settings(), "2025-12-04", NOW)
    assert confirmed.plan.history_start.isoformat() == "2025-12-04"
    narrow = replace(confirmed.plan, history_start=NOW.date())
    with pytest.raises(ValueError, match="history_start_after_confirmed_earliest_date"):
        replace(confirmed, plan=narrow)


def test_runner_rejects_narrowed_history_before_dart_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = json.dumps({"intake": json.loads(intake()), "execution": json.loads(settings())})
    monkeypatch.setenv("DART_API_KEY", "A" * 40)
    monkeypatch.setenv("UNIVERSE_CASH_CONFIG", config)
    monkeypatch.setenv("HISTORY_START", "2026-12-04")
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "not-created"))
    monkeypatch.setattr(universe_cash_runner, "_now", lambda: NOW)

    def forbidden(*_arguments: object) -> bytes:
        pytest.fail("a narrowed search must not contact DART")

    monkeypatch.setattr(universe_cash_runner, "fetch_bytes", forbidden)
    monkeypatch.setattr(universe_cash_runner, "fetch_dart_viewer", forbidden)
    assert universe_cash_runner.main() == 1
    assert not (tmp_path / "not-created").exists()


def test_offline_preview_shows_the_same_filing_window_defaults_and_limits(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"intake": json.loads(intake()), "execution": json.loads(settings())})
    )
    preview = invoke(
        tmp_path,
        config,
        "preview.json",
        "--history-start",
        "2025-12-03",
        execution_config=True,
    )
    assert preview.returncode == 0, preview.stdout + preview.stderr
    data = json.loads((tmp_path / "preview.json").read_text())
    assert data["status"] == "execution_plan_checked"
    assert data["confirmed_dates"]["earliest_date"] == "2025-12-04"
    assert data["filing_search"] == {"from": "2025-12-03", "through": "2026-12-04"}
    assert data["conditions"]["scope"] == {"value": "standalone", "origin": "approved_default"}
    assert data["conditions"]["universe"] == {
        "value": "listed_current",
        "origin": "approved_default",
    }
    assert data["execution_limits"]["max_companies"] == 1
    assert data["execution_limits"]["max_api_requests"] == 20
    assert data["collection_executed"] is False and data["user_confirmation_verified"] is False
