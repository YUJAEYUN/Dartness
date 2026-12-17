"""Append a batch of reviewed issues to a SQLite snapshot, rejecting silent replacement."""

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from .model import IssueRow, Terms, check_row

_SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")


def _record(
    db: sqlite3.Connection,
    table: str,
    key: dict[str, str | int],
    fields: dict[str, str | int | None],
) -> bool:
    """Table and column names are internal constants. Bind all source values."""
    data = {**key, **fields}
    inserted = db.execute(
        f"INSERT INTO {table} ({', '.join(data)}) VALUES ({', '.join('?' for _ in data)}) "
        f"ON CONFLICT ({', '.join(key)}) DO NOTHING RETURNING 1",
        tuple(data.values()),
    )
    if inserted.fetchone() is not None:
        return True
    where = " AND ".join(f"{k}=?" for k in key)
    existing = db.execute(
        f"SELECT {', '.join(fields)} FROM {table} WHERE {where}", tuple(key.values())
    ).fetchone()
    if existing is None or tuple(existing) != tuple(fields.values()):
        raise ValueError(f"{table}_conflict")
    return False


def _issue(db: sqlite3.Connection, row: IssueRow, terms: Terms) -> None:
    new = _record(
        db,
        "debt_issue",
        {"issue_id": row.issue_id},
        {
            "issuer_code": row.issuer_code,
            "kind": row.cells[1],
            "offering": row.cells[2],
            "issued_on": terms.issued_on.isoformat(),
            "maturity_on": terms.maturity_on.isoformat(),
            "amount_krw": terms.amount_krw,
            "rate_text": row.cells[5],
        },
    )
    if new:
        for manager in terms.managers:
            db.execute(
                "INSERT INTO debt_manager(issue_id, manager) VALUES (?, ?)",
                (row.issue_id, manager),
            ).close()
    else:
        managers = db.execute("SELECT manager FROM debt_manager WHERE issue_id=?", (row.issue_id,))
        if {record[0] for record in managers} != set(terms.managers):
            raise ValueError("debt_manager_conflict")


def _evidence(db: sqlite3.Connection, row: IssueRow) -> None:
    filing = row.filing
    _record(
        db,
        "debt_filing",
        {"receipt": filing.receipt},
        {
            "filer_code": filing.filer_code,
            "filed_on": filing.filed_on.isoformat(),
            "title": filing.title,
            "xml_sha256": filing.xml_sha256,
        },
    )
    _record(
        db,
        "debt_evidence",
        {"receipt": filing.receipt, "line": row.line},
        {
            "issue_id": row.issue_id,
            "issuer_code": row.issuer_code,
            "issuer_name": row.issuer_name,
            "section": row.section,
            "url": row.url,
            "unit": row.unit.strip(),
            "cells_json": json.dumps(row.cells, ensure_ascii=False),
            "as_of": row.as_of.isoformat() if row.as_of else None,
        },
    )


def save_issues(db: sqlite3.Connection, rows: Iterable[IssueRow]) -> None:
    """Own one transaction on an idle connection. Replaying identical rows is safe."""
    if db.in_transaction:
        raise ValueError("idle_connection_required")
    db.execute("PRAGMA foreign_keys = ON")
    try:
        db.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
        for row in rows:
            _issue(db, row, check_row(row))
            _evidence(db, row)
        db.execute("COMMIT")
    finally:
        if db.in_transaction:
            db.execute("ROLLBACK")
