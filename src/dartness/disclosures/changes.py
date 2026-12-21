"""Compare verified OpenDART listing windows. An absent row is not a withdrawal."""

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dartness.disclosures.bundle import collection_text, read_collection_json, verified_list
from dartness.disclosures.receipts import ensure_no_credential
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.types import Disclosure

_SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS filing_observations (
    id INTEGER PRIMARY KEY, scope TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
    collected_at TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE (scope, collected_at)
);
CREATE TABLE IF NOT EXISTS filing_events (
    observation INTEGER NOT NULL REFERENCES filing_observations(id),
    receipt TEXT NOT NULL, corp_code TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (observation, receipt)
);
CREATE INDEX IF NOT EXISTS filing_issuer ON filing_events(receipt, corp_code);
CREATE TRIGGER IF NOT EXISTS check_filing_issuer BEFORE INSERT ON filing_events
WHEN EXISTS (SELECT 1 FROM filing_events
             WHERE receipt = NEW.receipt AND corp_code != NEW.corp_code)
BEGIN SELECT RAISE(ABORT, 'filing_issuer_changed'); END;
"""


@dataclass(frozen=True)
class _Window:
    scope: str
    start: str
    end: str
    started_at: str
    collected_at: str
    rows: dict[str, Disclosure]

    def summary(self) -> dict[str, str]:
        return dict(
            scope=self.scope, start=self.start, end=self.end, collected_at=self.collected_at
        )


def _load(path: Path) -> _Window:
    manifest = read_collection_json(path)
    result = verified_list(path, manifest)
    request = result.request
    start = datetime.fromisoformat(collection_text(manifest.get("started_at")))
    end = datetime.fromisoformat(collection_text(manifest.get("collected_at")))
    if start.utcoffset() is None or end.utcoffset() is None or start > end:
        raise ValueError("invalid_observation_time")
    if request.end > end.astimezone(ZoneInfo("Asia/Seoul")).date():
        raise ValueError("unobserved_dates")
    return _Window(
        request.corp_code or f"market-{request.start:%Y-%m}",
        request.start.isoformat(),
        request.end.isoformat(),
        start.astimezone(UTC).isoformat(timespec="microseconds"),
        end.astimezone(UTC).isoformat(timespec="microseconds"),
        {item.receipt: item for item in result.items},
    )


def _payload(row: Disclosure) -> str:
    return json.dumps({**asdict(row), "filed_on": row.filed_on.isoformat()}, ensure_ascii=False)


def _advance(db: sqlite3.Connection, window: _Window, digest: str) -> tuple[int | None, bool]:
    last = db.execute(
        """SELECT end, collected_at, digest FROM filing_observations
           WHERE scope = ? ORDER BY collected_at DESC LIMIT 1""",
        (window.scope,),
    ).fetchone()
    if last:
        end, observed, previous = last
        if window.collected_at == observed and digest == previous:
            return None, False
        if window.collected_at <= observed or window.started_at < observed:
            raise CollectionError("listing_time_conflict")
        if not window.start <= end <= window.end:
            raise CollectionError("listing_overlap_required")
    cursor = db.execute(
        """INSERT INTO filing_observations(scope, start, end, collected_at, digest)
           VALUES (:scope, :start, :end, :collected_at, :digest)""",
        {**window.summary(), "digest": digest},
    )
    return cursor.lastrowid, last is None


def _prior(db: sqlite3.Connection, scope: str) -> dict[str, tuple[str, str]]:
    rows = db.execute(
        """WITH latest AS (
               SELECT receipt, MAX(observation) AS observation
               FROM filing_events JOIN filing_observations ON observation = id
               WHERE scope = ? GROUP BY receipt
           )
           SELECT receipt, kind, payload FROM latest
           JOIN filing_events USING (observation, receipt)""",
        (scope,),
    )
    return {receipt: (kind, payload) for receipt, kind, payload in rows}


def _compare(
    window: _Window,
    current: dict[str, str],
    prior: dict[str, tuple[str, str]],
    first: bool,
) -> dict[str, tuple[str, str]]:
    changes = {}
    for receipt, payload in current.items():
        if receipt not in prior:
            changes[receipt] = ("initial" if first else "new", payload)
        elif prior[receipt][0] == "not_seen":
            changes[receipt] = ("restored", payload)
        elif prior[receipt][1] != payload:
            changes[receipt] = ("changed", payload)
    for receipt in prior.keys() - current.keys():
        kind, payload = prior[receipt]
        if kind != "not_seen" and window.start <= json.loads(payload)["filed_on"] <= window.end:
            changes[receipt] = ("not_seen", payload)
    return changes


def _events(db: sqlite3.Connection, window: _Window) -> list[dict[str, str]]:
    rows = db.execute(
        """SELECT kind, payload FROM filing_events JOIN filing_observations ON observation = id
           WHERE scope = ? AND collected_at = ? ORDER BY receipt""",
        (window.scope, window.collected_at),
    )
    events = []
    for kind, payload in rows:
        item = json.loads(payload)
        item["filed_on"] = date.fromisoformat(item["filed_on"])
        row = Disclosure(**item)
        events.append(
            {
                "kind": kind,
                "receipt": row.receipt,
                "corp_code": row.corp_code,
                "filed_on": row.filed_on.isoformat(),
                "source_url": row.source_url,
            }
        )
    return events


def _record(db: sqlite3.Connection, window: _Window, keys: tuple[str, ...]) -> dict[str, object]:
    current = {receipt: _payload(row) for receipt, row in window.rows.items()}
    encoded = json.dumps(
        [window.summary(), window.started_at, current], sort_keys=True, ensure_ascii=False
    )
    ensure_no_credential(encoded, {}, keys)
    db.executescript(_SCHEMA)
    batch, first = _advance(db, window, hashlib.sha256(encoded.encode()).hexdigest())
    changes = {} if batch is None else _compare(window, current, _prior(db, window.scope), first)
    db.executemany(
        "INSERT INTO filing_events VALUES (?, ?, ?, ?, ?)",
        (
            (batch, receipt, json.loads(payload)["corp_code"], kind, payload)
            for receipt, (kind, payload) in sorted(changes.items())
        ),
    )
    events = _events(db, window)
    if batch is not None and len(events) != len(changes):
        raise CollectionError("filing_event_count_mismatch")
    ensure_no_credential(json.dumps(events, ensure_ascii=False), {}, keys)
    return {
        **window.summary(),
        "replayed": batch is None,
        "observed_count": len(current),
        "unchanged_count": len(current.keys() - changes.keys()),
        "changes": events if batch is not None else [],
        "recorded_changes": events if batch is None else [],
    }


def record_changes(manifest: Path, database: Path, keys: tuple[str, ...]) -> dict[str, object]:
    try:
        ensure_no_credential(f"{database.absolute()}\n{database.resolve()}", {}, keys)
        window = _load(manifest)
    except (OSError, ValueError, CollectionError, RuntimeError, OverflowError):
        raise CollectionError("invalid_listing_bundle") from None
    if database.is_symlink() or str(database) == ":memory:":
        raise CollectionError("invalid_listing_database")
    try:
        with closing(sqlite3.connect(database)) as db, db:
            return _record(db, window, keys)
    except (sqlite3.Error, ValueError, KeyError, TypeError):
        raise CollectionError("listing_database_error") from None
