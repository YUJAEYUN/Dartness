"""삼양식품 공개 공시 발췌로 저장 규칙을 검증한다. 추출기 평가는 아니다.

2026-12-09 저장본의 20261116001082.xml을 12월 17일 대조했다.
2026-09-30 기준 채무증권 발행실적의 권면총액(백만원), 금리(%), 주관회사.
issue_id는 검증용 내부 번호이고 line은 주관회사 셀의 XML 줄 번호다.
"""

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import date

import pytest

from dartness.debt import Filing, IssueRow, save_issues

FILING = Filing(
    receipt="20261116001082",
    filer_code="00126955",
    filed_on=date(2026, 11, 16),
    title="분기보고서 (2026.09)",
    xml_sha256="8279782a86f94940cfdfdd9df932475b795503d4aeba343116ba17ac24bccc92",
)
VIEWER = (
    "https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116001082&dcmNo=11659515"
    "&eleId=81&offset=2467623&length=65228&dtd=dart4.xsd#:~:text="
)


def _row(number: int, line: int, cells: str, managers: tuple[str, ...]) -> IssueRow:
    values = ("삼양식품(주)", "회사채", "공모", *cells.split("|"))
    return IssueRow(
        issue_id=f"sam-{number}",
        issuer_code="00126955",
        issuer_name="삼양식품",
        filing=FILING,
        line=line,
        section=f"7. 증권의 발행을 통한 자금조달에 관한 사항 › 발행실적 표 {number}번째 행",
        url=VIEWER + values[5],
        cells=values,
        unit="백만원",
        managers=managers,
    )


A = _row(
    4,
    31323,
    "2026년 04월 24일|90,000|3.888|AA- (NICE신용, 한기평, 한신평)|"
    "2028년 04월 24일|미상환|KB증권미래에셋증권하나증권",
    ("KB증권", "미래에셋증권", "하나증권"),
)
B = _row(
    5,
    31340,
    "2026년 04월 24일|110,000|4.005|AA- (NICE신용, 한기평, 한신평)|"
    "2029년 04월 24일|미상환|KB증권미래에셋증권하나증권",
    ("KB증권", "미래에셋증권", "하나증권"),
)
C = _row(
    1,
    31280,
    "2024년 04월 17일|50,000|4.057|A0(NICE신용, 한기평)|2026년 04월 17일|상환|한국투자증권하나증권",
    ("한국투자증권", "하나증권"),
)
D = _row(
    2,
    31293,
    "2024년 04월 17일|50,000|4.063|A0(NICE신용, 한기평)|"
    "2027년 04월 16일|미상환|한국투자증권하나증권",
    ("한국투자증권", "하나증권"),
)


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(":memory:")
    try:
        yield conn
    finally:
        conn.close()


def test_two_issues_six_manager_roles_and_exact_replay(db: sqlite3.Connection) -> None:
    save_issues(db, [A, B])
    save_issues(db, [B, A])
    assert db.execute(
        "SELECT issuer_code, issued_on, maturity_on, amount_krw "
        "FROM debt_issue ORDER BY maturity_on"
    ).fetchall() == [
        ("00126955", "2026-04-24", "2028-04-24", 90_000_000_000),
        ("00126955", "2026-04-24", "2029-04-24", 110_000_000_000),
    ]
    assert set(db.execute("SELECT issue_id, manager FROM debt_manager")) == {
        (row.issue_id, manager) for row in (A, B) for manager in row.managers
    }
    assert db.execute("SELECT count(*) FROM debt_manager").fetchone() == (6,)
    assert db.execute("SELECT count(*) FROM debt_evidence").fetchone() == (2,)


def test_equal_amounts_on_the_same_day_are_distinct_issues(db: sqlite3.Connection) -> None:
    save_issues(db, [C, D])
    assert db.execute("SELECT count(*), sum(amount_krw) FROM debt_issue").fetchone() == (
        2,
        100_000_000_000,
    )


def test_another_filing_proves_the_same_issue(db: sqlite3.Connection) -> None:
    # Synthetic second report, deliberately reusing the business identity.
    later = replace(
        FILING, receipt="20261217000001", filed_on=date(2026, 12, 17), xml_sha256="a" * 64
    )
    repeated = replace(A, filing=later, line=127, url=A.url.replace(FILING.receipt, later.receipt))
    save_issues(db, [A, repeated])
    assert db.execute("SELECT count(*) FROM debt_manager").fetchone() == (3,)
    assert db.execute("SELECT sum(amount_krw) FROM debt_issue").fetchone() == (90_000_000_000,)
    assert set(db.execute("SELECT receipt, line, issue_id FROM debt_evidence")) == {
        (FILING.receipt, 31323, A.issue_id),
        (later.receipt, 127, A.issue_id),
    }


@pytest.mark.parametrize(
    "bad",
    [
        replace(A, issuer_code="01234567"),
        replace(A, cells=("다른회사", *A.cells[1:])),
        replace(A, unit=""),
        replace(A, unit="USD"),
        replace(A, cells=(*A.cells[:4], "-", *A.cells[5:])),
        replace(A, cells=(*A.cells[:7], "2026.04.23", *A.cells[8:])),
        replace(A, managers=("하나증권",)),
        replace(A, managers=A.managers * 2, cells=(*A.cells[:-1], A.cells[-1] * 2)),
        replace(A, url=VIEWER + "9.9999"),
        replace(A, url=A.url.replace(FILING.receipt, "20261116001083")),
        replace(A, line=0),
        replace(A, issue_id=C.issue_id),
        replace(C, issue_id="different-issue"),
        replace(A, filing=replace(FILING, xml_sha256="b" * 64)),
    ],
)
def test_synthetic_conflicts_rollback_the_whole_batch(
    db: sqlite3.Connection, bad: IssueRow
) -> None:
    save_issues(db, [C])
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        save_issues(db, [B, bad])
    assert db.execute("SELECT issue_id FROM debt_issue").fetchall() == [(C.issue_id,)]
    assert db.execute("SELECT line FROM debt_evidence").fetchall() == [(C.line,)]
    assert db.execute("SELECT count(*) FROM debt_manager").fetchone() == (2,)


def test_manager_lookup_uses_consistent_names(db: sqlite3.Connection) -> None:
    # Synthetic spelling variations. Keep the raw cell separately from search labels.
    variant = replace(
        A,
        managers=("KB증권", "미래에셋증권", "하나증권(주)"),
        cells=(*A.cells[:-1], "케이비증권,미래에셋증권,하나증권(주)"),
    )
    save_issues(db, [variant])
    assert db.execute("SELECT issue_id FROM debt_manager WHERE manager='하나증권'").fetchall() == [
        (A.issue_id,)
    ]
    assert db.execute("SELECT json_extract(cells_json, '$[9]') FROM debt_evidence").fetchone() == (
        variant.cells[-1],
    )


def test_changed_row_count_setting_does_not_change_inserts(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA count_changes=ON")
    save_issues(db, [A, A])
    assert db.execute("SELECT count(*) FROM debt_issue").fetchone() == (1,)


def test_changing_managers_cannot_extend_existing_issue(db: sqlite3.Connection) -> None:
    save_issues(db, [C])
    changed = replace(C, managers=("하나증권",), cells=(*C.cells[:-1], "하나증권"))
    with pytest.raises(ValueError, match="manager_conflict"):
        save_issues(db, [changed])


def test_storage_constraints_and_caller_transaction(db: sqlite3.Connection) -> None:
    save_issues(db, [A])
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO debt_manager VALUES ('unknown','가상기관')")
    db.rollback()
    db.execute("BEGIN")
    with pytest.raises(ValueError, match="idle_connection"):
        save_issues(db, [C])
    assert db.in_transaction
    db.rollback()


def test_verified_alias_and_other_krw_unit(db: sqlite3.Connection) -> None:
    # Synthetic verified alias, synthetic source unit, same economic amount.
    variant = replace(
        A,
        cells=("과거상호", *A.cells[1:4], "900", *A.cells[5:]),
        unit="억원",
        as_of=date(2026, 9, 30),
    )
    with pytest.raises(ValueError, match="issuer_label"):
        save_issues(db, [variant])
    save_issues(db, [replace(variant, issuer_aliases=("과거상호",))])
    assert db.execute("SELECT amount_krw FROM debt_issue").fetchone() == (90_000_000_000,)
    assert db.execute("SELECT as_of, unit FROM debt_evidence").fetchone() == ("2026-09-30", "억원")


@pytest.mark.parametrize(
    "bad",
    [
        replace(A, issue_id=" "),
        replace(A, filing=replace(FILING, xml_sha256="invalid")),
        replace(A, cells=A.cells[:-1]),
        replace(A, cells=(*A.cells[:4], "0.1", *A.cells[5:]), unit="원"),
        replace(A, cells=(*A.cells[:3], "2026.02.30", *A.cells[4:])),
        replace(A, as_of=date(2026, 4, 23)),
        replace(A, as_of=date(2026, 11, 17)),
        replace(A, url=A.url.split("#")[0]),
        replace(A, url=A.url.replace("dart.fss.or.kr", "example.org")),
        replace(
            A, managers=("하나증권", "하나증권㈜"), cells=(*A.cells[:-1], "하나증권,하나증권㈜")
        ),
    ],
)
def test_invalid_batch_leaves_connection_reusable(db: sqlite3.Connection, bad: IssueRow) -> None:
    with pytest.raises(ValueError):
        save_issues(db, [bad])
    save_issues(db, [B])
    assert db.execute("SELECT issue_id FROM debt_issue").fetchall() == [(B.issue_id,)]
