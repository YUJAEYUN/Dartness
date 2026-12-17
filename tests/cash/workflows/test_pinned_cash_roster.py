"""Synthetic full-roster receipts exercise read-only checkpoint references."""

import hashlib
import json
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from dartness.cash.checkpoint import CheckpointError, load_pinned_cash_roster, plan_fingerprint
from dartness.cash.workflows.universe import UniverseCashPlan
from dartness.companies.universe import ListedCompany, UniverseSnapshot
from tests.cash.workflows.test_universe_cash import Sources

DAY = date(2026, 12, 8)
CREATED = datetime(2026, 12, 7, 15, tzinfo=UTC)
OBSERVED = CREATED + timedelta(minutes=1)
SAVED = CREATED + timedelta(minutes=2)
NOW = CREATED + timedelta(minutes=3)
CODE = "a" * 64
type SavedRoster = tuple[Path, str, UniverseCashPlan, UniverseSnapshot]


def write_receipt(path: Path, data: dict[str, object]) -> str:
    payload = json.dumps(data, default=str).encode()
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


@pytest.fixture
def saved_roster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SavedRoster:
    monkeypatch.setattr("dartness.cash.checkpoint.code_fingerprint", lambda: CODE)
    plan = replace(Sources().plan(), history_start=date(2025, 12, 8), max_api_requests=4_100)
    companies = tuple(
        ListedCompany(
            f"{i:08}", f"Synthetic company {i}", "YKN"[i % 3], f"{i:06}", (f"{i:06}",), (DAY,)
        )
        for i in range(1, 2_769)
    )
    universe = UniverseSnapshot(
        DAY,
        CREATED,
        OBSERVED,
        "b" * 64,
        tuple((c.corp_code, "c" * 64) for c in companies),
        companies,
        (),
        len(companies) + 1,
    )
    path = tmp_path / "initial" / "checkpoint.json"
    path.parent.mkdir()
    pin = write_receipt(
        path,
        {
            "version": "cash-checkpoint-v1",
            "plan_sha256": plan_fingerprint(plan),
            "code_sha256": CODE,
            "execution_date": DAY.isoformat(),
            "created_at": CREATED.isoformat(),
            "updated_at": SAVED.isoformat(),
            "api_reserved": universe.requests,
            "web_reserved": 0,
            "universe": asdict(universe),
            "sources": {},
            "table_failures": {},
            "attempts": {},
            "financial": {"synthetic": {"blob": "d" * 64}},
            "last_provider_stop": None,
        },
    )
    return path, pin, plan, universe


def test_loads_exact_roster_without_financial_blobs_or_consuming_checkpoint(
    saved_roster: SavedRoster,
) -> None:
    path, pin, plan, universe = saved_roster
    assert load_pinned_cash_roster(path, pin, plan, NOW) == universe
    assert list(path.parent.iterdir()) == [path]
    consumed = path.with_name("consumed.json")
    consumed.write_bytes(b"original claim")
    assert load_pinned_cash_roster(path, pin, plan, NOW) == universe
    assert consumed.read_bytes() == b"original claim"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == pin
    assert set(path.parent.iterdir()) == {path, consumed}


def test_requires_exact_receipt_code_conditions_and_full_plan(
    saved_roster: SavedRoster, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, pin, plan, _ = saved_roster
    with pytest.raises(CheckpointError, match="external_digest_required"):
        load_pinned_cash_roster(path, "bad", plan, NOW)
    with pytest.raises(CheckpointError, match="external_hash_mismatch"):
        load_pinned_cash_roster(path, "0" * 64, plan, NOW)
    with pytest.raises(CheckpointError, match="condition_or_code_changed"):
        load_pinned_cash_roster(path, pin, replace(plan, minimum_krw=Decimal(1)), NOW)
    with pytest.raises(CheckpointError, match="full_roster_plan_required"):
        load_pinned_cash_roster(path, pin, replace(plan, target_codes=("00000001",)), NOW)
    monkeypatch.setattr("dartness.cash.checkpoint.code_fingerprint", lambda: "f" * 64)
    with pytest.raises(CheckpointError, match="condition_or_code_changed"):
        load_pinned_cash_roster(path, pin, plan, NOW)


def test_requires_regular_file_and_root(saved_roster: SavedRoster, tmp_path: Path) -> None:
    path, pin, plan, _ = saved_roster
    root_alias = tmp_path / "root-alias"
    root_alias.symlink_to(path.parent, target_is_directory=True)
    with pytest.raises(CheckpointError, match="regular_path_required"):
        load_pinned_cash_roster(root_alias / path.name, pin, plan, NOW)
    other = tmp_path / "file-alias"
    other.mkdir()
    alias = other / path.name
    alias.symlink_to(path)
    with pytest.raises(CheckpointError, match="regular_file_required"):
        load_pinned_cash_roster(alias, pin, plan, NOW)


def test_requires_completed_roster_observed_before_now_on_same_seoul_day(
    saved_roster: SavedRoster,
) -> None:
    path, pin, plan, _ = saved_roster
    with pytest.raises(CheckpointError, match="same_execution_day_required"):
        load_pinned_cash_roster(path, pin, plan, CREATED - timedelta(seconds=1))
    data = json.loads(path.read_bytes())
    pin = write_receipt(path, data)
    with pytest.raises(CheckpointError, match="observation_order"):
        load_pinned_cash_roster(path, pin, plan, OBSERVED)
    data["universe"] = None
    pin = write_receipt(path, data)
    with pytest.raises(CheckpointError, match="universe_required"):
        load_pinned_cash_roster(path, pin, plan, NOW)


def test_accepts_a_changed_roster_size_and_rejects_unpaired_profile_metadata(
    saved_roster: SavedRoster,
) -> None:
    path, _, plan, _ = saved_roster
    data = json.loads(path.read_bytes())
    data["universe"]["companies"].pop()
    data["universe"]["profile_sha256"].pop()
    data["universe"]["requests"] -= 1
    pin = write_receipt(path, data)
    assert len(load_pinned_cash_roster(path, pin, plan, NOW).companies) == 2_767
    data["universe"]["companies"].pop()
    pin = write_receipt(path, data)
    with pytest.raises(CheckpointError, match="checkpoint_roster_invalid"):
        load_pinned_cash_roster(path, pin, plan, NOW)
