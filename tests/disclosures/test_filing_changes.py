"""Offline acceptance cases for #267. Expected events come from the saved observations."""

import json
import sqlite3
from contextlib import closing
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import TypedDict, cast

import pytest

from dartness.disclosures.collection import collect_history
from dartness.disclosures.listing import ListRequest
from dartness.filing_tools import main
from tests import FIXTURES

COMPANY = "00000001"
OTHER = "00000002"
EARLY = "20261125000001"
REPORT = "20261126000001"
LATE = "20261126000002"
CORRECTION = "20261127000003"
type Capture = pytest.CaptureFixture[str]
type Row = dict[str, str]


def _row(receipt: str, company: str = COMPANY, **fields: str) -> Row:
    return {
        "corp_code": company,
        "corp_name": f"합성법인{company}",
        "corp_cls": "Y",
        "stock_code": "",
        "rcept_dt": receipt[:8],
        "rcept_no": receipt,
        "report_nm": "분기보고서 (2026.09)",
        "flr_nm": "공시팀",
        "rm": "",
        **fields,
    }


def _save(
    folder: Path,
    minute: int,
    *rows: Row,
    start: int = 25,
    end: int = 26,
    company: str = "",
) -> Path:
    """Write a complete synthetic listing page and matching on-disk collection metadata."""
    stamp = f"2026-11-30T12:{minute:02d}:00+09:00"
    first, last = date(2026, 11, start), date(2026, 11, end)
    page = {
        "status": "000",
        "page_no": 1,
        "page_count": 100,
        "total_page": 1,
        "total_count": len(rows),
        "list": rows,
    }
    payload = json.dumps(page if rows else {"status": "013"}).encode()
    if company:
        manifest, files = collect_history(
            lambda _endpoint, _params: payload,
            ListRequest(first, last, company),
            clock=lambda: datetime.fromisoformat(stamp),
        )
    else:
        params = {
            "bgn_de": first.strftime("%Y%m%d"),
            "end_de": last.strftime("%Y%m%d"),
            "page_no": "1",
            "page_count": "100",
            "sort": "date",
            "sort_mth": "asc",
            "last_reprt_at": "N",
        }
        response = {
            "file": "page.json",
            "parameters": params,
            "response_sha256": sha256(payload).hexdigest(),
        }
        manifest = {
            "mode": "market_discovery_window",
            "complete": True,
            "start": first.isoformat(),
            "end": last.isoformat(),
            "started_at": stamp,
            "collected_at": stamp,
            "filing_count": len(rows),
            "request_count": 1,
            "responses": [response],
        }
        files = {"page.json": payload}
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


class Result(TypedDict):
    observed_count: int
    unchanged_count: int
    replayed: bool
    changes: list[Row]


def _run(db: Path, path: Path) -> int:
    return main(["changes", "--database", str(db), "--list-manifest", str(path)])


def _ok(db: Path, path: Path, capsys: Capture) -> Result:
    assert _run(db, path) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok" and result["tool"] == "changes"
    for entry in result["changes"]:
        expected = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={entry['receipt']}"
        assert entry["source_url"] == expected
    return cast(Result, result)


def _events(result: Result) -> list[tuple[str, str, str]]:
    return sorted((row["receipt"], row["corp_code"], row["kind"]) for row in result["changes"])


def _snapshot(db: Path) -> tuple[str, ...]:
    with closing(sqlite3.connect(db)) as connection:
        return tuple(connection.iterdump())


def _reject(db: Path, path: Path, capsys: Capture) -> None:
    before = _snapshot(db)
    assert _run(db, path) != 0
    capsys.readouterr()
    assert _snapshot(db) == before


def test_public_company_history_replay_preserves_original_and_correction_separately(
    tmp_path: Path, capsys: Capture
) -> None:
    path = FIXTURES / "corrections/hd-history-2026/history-manifest.json"
    db = tmp_path / "filings.sqlite"
    first = _ok(db, path, capsys)
    assert first["replayed"] is False
    assert first["observed_count"] == len(first["changes"]) == 50
    assert first["unchanged_count"] == 0
    assert ("20260515001815", "01205842", "initial") in _events(first)
    assert ("20260602000487", "01205842", "initial") in _events(first)

    before = _snapshot(db)
    again = _ok(db, path, capsys)
    assert again["replayed"] is True
    assert again["observed_count"] == again["unchanged_count"] == 50
    assert again["changes"] == []
    assert _snapshot(db) == before


def test_overlap_detects_late_filing_and_limits_absences_to_observed_dates(
    tmp_path: Path, capsys: Capture
) -> None:
    db = tmp_path / "filings.sqlite"
    first = _save(tmp_path, 1, _row(EARLY), _row(REPORT))
    assert _events(_ok(db, first, capsys)) == [
        (EARLY, COMPANY, "initial"),
        (REPORT, COMPANY, "initial"),
    ]
    late = _row(LATE, OTHER, report_nm="단일판매ㆍ공급계약체결")
    second = _save(tmp_path, 2, _row(REPORT), late, start=26, end=27)
    result = _ok(db, second, capsys)
    assert result["observed_count"] == 2 and result["unchanged_count"] == 1
    assert _events(result) == [(LATE, OTHER, "new")]

    missing = _save(tmp_path, 3, late, start=26, end=28)
    assert _events(_ok(db, missing, capsys)) == [(REPORT, COMPANY, "not_seen")]
    repeated = _ok(db, _save(tmp_path, 4, late, start=26, end=28), capsys)
    assert repeated["changes"] == [] and repeated["replayed"] is False
    found = _save(tmp_path, 5, _row(REPORT), late, start=26, end=28)
    assert _events(_ok(db, found, capsys)) == [(REPORT, COMPANY, "restored")]


def test_remark_and_title_changes_do_not_merge_distinct_receipts(
    tmp_path: Path, capsys: Capture
) -> None:
    db = tmp_path / "filings.sqlite"
    _ok(db, _save(tmp_path, 1, _row(REPORT)), capsys)
    correction = _row(CORRECTION, report_nm="[기재정정]분기보고서 (2026.09)")
    second = _save(tmp_path, 2, _row(REPORT, rm="정"), correction, end=27)
    assert _events(_ok(db, second, capsys)) == [
        (REPORT, COMPANY, "changed"),
        (CORRECTION, COMPANY, "new"),
    ]
    third = _save(
        tmp_path, 3, _row(REPORT, rm="정", report_nm="분기보고서(2026.09)"), correction, end=27
    )
    assert _events(_ok(db, third, capsys)) == [(REPORT, COMPANY, "changed")]


def test_company_and_market_histories_are_independent(tmp_path: Path, capsys: Capture) -> None:
    db = tmp_path / "filings.sqlite"
    _ok(db, _save(tmp_path, 4, _row(REPORT), _row(LATE, OTHER)), capsys)
    for company, receipt in ((COMPANY, REPORT), (OTHER, LATE)):
        path = _save(tmp_path, 1, _row(receipt, company), company=company)
        assert _events(_ok(db, path, capsys)) == [(receipt, company, "initial")]
    empty = _save(tmp_path, 2, company=COMPANY)
    assert _events(_ok(db, empty, capsys)) == [(REPORT, COMPANY, "not_seen")]
    market = _save(tmp_path, 5, _row(REPORT), _row(LATE, OTHER))
    assert _ok(db, market, capsys)["unchanged_count"] == 2


def test_invalid_observations_do_not_advance_the_checkpoint(
    tmp_path: Path, capsys: Capture
) -> None:
    db = tmp_path / "filings.sqlite"
    _ok(db, _save(tmp_path, 2, _row(REPORT)), capsys)
    _reject(db, _save(tmp_path, 1, _row(REPORT)), capsys)
    _reject(db, _save(tmp_path, 2, _row(REPORT, rm="정")), capsys)
    _reject(db, _save(tmp_path, 3, start=27, end=27), capsys)
    _reject(db, _save(tmp_path, 3, end=25), capsys)
    _reject(db, _save(tmp_path, 3, _row(REPORT, OTHER)), capsys)
    _reject(db, _save(tmp_path, 3, _row(REPORT), _row(REPORT)), capsys)
    path = _save(tmp_path, 3, _row(REPORT))
    (tmp_path / "page.json").write_bytes(b'{"status":"013"}')
    _reject(db, path, capsys)
    valid = _save(tmp_path, 3, _row(REPORT), _row(LATE))
    assert _events(_ok(db, valid, capsys)) == [(LATE, COMPANY, "new")]


def test_failed_insert_rolls_back_all_changes_and_allows_retry(
    tmp_path: Path, capsys: Capture
) -> None:
    db = tmp_path / "filings.sqlite"
    _ok(db, _save(tmp_path, 1, _row(REPORT)), capsys)
    batch = _save(tmp_path, 2, _row(REPORT, rm="정"), _row(CORRECTION), end=27)
    with closing(sqlite3.connect(db)) as connection:
        connection.execute(
            f"""CREATE TRIGGER interrupt_batch BEFORE INSERT ON filing_events
            WHEN NEW.receipt = '{CORRECTION}' BEGIN SELECT RAISE(ABORT, 'test'); END"""
        )
    _reject(db, batch, capsys)
    with closing(sqlite3.connect(db)) as connection:
        connection.execute("DROP TRIGGER interrupt_batch")
    assert _events(_ok(db, batch, capsys)) == [
        (REPORT, COMPANY, "changed"),
        (CORRECTION, COMPANY, "new"),
    ]


def test_retry_can_recover_the_last_committed_events_after_output_loss(
    tmp_path: Path, capsys: Capture
) -> None:
    db = tmp_path / "filings.sqlite"
    _ok(db, _save(tmp_path, 1, _row(REPORT)), capsys)
    path = _save(tmp_path, 2, _row(LATE))
    _ok(db, path, capsys)
    before = _snapshot(db)
    assert _run(db, path) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["replayed"] and result["changes"] == []
    assert [(x["receipt"], x["kind"]) for x in result["recorded_changes"]] == [
        (REPORT, "not_seen"),
        (LATE, "new"),
    ]
    assert _snapshot(db) == before


def test_cannot_replace_a_completed_observation_with_a_concurrent_or_future_window(
    tmp_path: Path, capsys: Capture
) -> None:
    db = tmp_path / "filings.sqlite"
    _ok(db, _save(tmp_path, 2, _row(REPORT)), capsys)
    path = _save(tmp_path, 3)
    data = json.loads(path.read_text())
    data["started_at"] = "2026-11-30T12:01:00+09:00"
    path.write_text(json.dumps(data))
    _reject(db, path, capsys)
    path = _save(tmp_path, 4, end=30)
    data = json.loads(path.read_text())
    data["started_at"] = data["collected_at"] = "2026-11-29T23:59:59+09:00"
    path.write_text(json.dumps(data))
    _reject(tmp_path / "future.sqlite", path, capsys)


def test_never_write_an_output_path_containing_the_key(
    tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = "synthetic-secret-do-not-publish"
    monkeypatch.setenv("DART_API_KEY", marker)
    db = tmp_path / (marker + ".db")
    assert _run(db, _save(tmp_path, 1, _row(REPORT))) != 0
    assert not db.exists()
    assert marker not in capsys.readouterr().out
