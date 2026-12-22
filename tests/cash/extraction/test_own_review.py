"""Agent-located own statements: one real annual report and synthetic conflicting variants."""

import hashlib
import io
import json
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from dartness.cash.contract import CashNeedsReview, CashQuery, CashValue
from dartness.cash.extraction.own_review import find_own_review_area
from dartness.cash.result import CashReportResult
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.workflows.report import inspect_cash_report, pending_own_task
from dartness.disclosures.types import Disclosure
from dartness.review.interpretation import AgentRole, AgentRun
from tests import FIXTURES

AS_OF = date(2025, 12, 31)
CHECKED = datetime(2026, 12, 9, tzinfo=UTC)
REAL = "20260318000509"
SYNTHETIC = "20260301000001"
CORP = "12345678"
# Read from lines 4258 and 5100 of the archived filing, not from program output.
REAL_AMOUNT = "1,737,654,544"

DOCUMENT = """<DOCUMENT>
<DOCUMENT-NAME ACODE="11011">사업보고서</DOCUMENT-NAME>
<COMPANY-NAME AREGCIK="12345678">가람(주)</COMPANY-NAME>
<BODY><COVER><P>(제 8 기)</P>
<TU AUNIT="PERIODFROM" AUNITVALUE="20250101">2025년 01월 01일</TU>
<TU AUNIT="PERIODTO" AUNITVALUE="20251231">2025년 12월 31일</TU></COVER>
<SECTION-1><TITLE AASSOCNOTE="D-0-3-0-0">III. 재무에 관한 사항</TITLE>
<SECTION-2><TITLE AASSOCNOTE="D-0-3-4-0">4. 재무제표</TITLE>
<P>가. 재무상태표</P>
<P>제8기 2025년 12월 31일 현재 제7기 2024년 12월 31일 현재</P>
<TABLE><TR><TD>주식회사 가람</TD><TD>(단위 : 천원)</TD></TR></TABLE>
<TABLE><TR><TH>과목</TH><TH>2025연도(제8기)</TH><TH>2024연도(제7기)</TH></TR>
<TR><TD>현금및현금성자산</TD><TD>1,234</TD><TD>9,876</TD></TR>
<TR><TD>자산총계</TD><TD>5,000</TD><TD>10,000</TD></TR></TABLE>
<P>나. 현금흐름표</P>
<P>제8기 2025년 1월 1일부터 2025년 12월 31일까지</P>
<TABLE><TR><TD>주식회사 가람</TD><TD>(단위 : 천원)</TD></TR></TABLE>
<TABLE><TR><TH>과목</TH><TH>2025연도(제8기)</TH><TH>2024연도(제7기)</TH></TR>
<TR><TD>Ⅴ. 기초의 현금</TD><TD>9,876</TD><TD>100</TD></TR>
<TR><TD>Ⅵ. 기말의 현금</TD><TD>1,234</TD><TD>9,876</TD></TR></TABLE>
</SECTION-2></SECTION-1></BODY></DOCUMENT>"""


def _disclosure(receipt: str, corp_code: str) -> Disclosure:
    filed = date(int(receipt[:4]), int(receipt[4:6]), int(receipt[6:8]))
    return Disclosure(
        receipt, corp_code, "가람", "N", "000000", "사업보고서 (2025.12)", filed, "가람", ""
    )


def _archive(document: str) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(SYNTHETIC + ".xml", document)
    return stream.getvalue()


class Readers:
    """Two sessions that point at cells by their printed text."""

    def __init__(
        self, wanted: dict[str, str] | None = None, *, second: dict[str, int] | None = None
    ) -> None:
        self.wanted = {
            "account": "현금및현금성자산",
            "header": "2025연도(제8기)",
            "value": "1,234",
            "period": "제8기 2025년 12월 31일 현재 제7기 2024년 12월 31일 현재",
            "unit": "(단위 : 천원)",
            **(wanted or {}),
        }
        self.second = second
        self.tasks: list[CellTask] = []

    def __call__(self, task: CellTask, role: AgentRole) -> AgentRun:
        self.tasks.append(task)
        chosen = {
            key: next(node.id for node in task.nodes if node.text == text)
            for key, text in self.wanted.items()
        }
        if role == "reviewer" and self.second:
            chosen.update(self.second)
        answer = {
            "task_sha256": task.fingerprint,
            "decision": "select",
            "selection": chosen,
            "reason": "synthetic selection",
        }
        return AgentRun(role, json.dumps(answer), "synthetic")


def _inspect(
    archive: bytes,
    readers: Readers | None,
    *,
    receipt: str = SYNTHETIC,
    corp_code: str = CORP,
    minimum: int = 1,
) -> CashReportResult:
    return inspect_cash_report(
        _disclosure(receipt, corp_code),
        CashQuery(corp_code, AS_OF),
        "standalone",
        Decimal(minimum),
        archive,
        CHECKED,
        cell_reviewer=readers,
    )


def _real() -> tuple[bytes, dict[str, str]]:
    folder = FIXTURES / "cash/own-agent-review"
    origin = json.loads((folder / "origin.json").read_text())[REAL]
    archive = (folder / f"{REAL}.zip").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == origin["archive_sha256"]
    return archive, origin


def test_real_annual_report_is_confirmed_only_with_a_checked_selection() -> None:
    archive, origin = _real()
    held = _inspect(archive, None, receipt=REAL, corp_code=origin["corp_code"])
    assert held.status == "needs_review"
    task = pending_own_task(held, archive)
    assert task is not None

    period = next(n.text for n in task.nodes if "2025년 12월 31일 현재" in n.text)
    readers = Readers({"header": "제29기", "value": REAL_AMOUNT, "period": period, "unit": period})
    result = _inspect(archive, readers, receipt=REAL, corp_code=origin["corp_code"])
    assert result.status == "document_match"
    assert isinstance(result.value, CashValue)
    assert result.value.raw_amount.raw_value == REAL_AMOUNT
    assert result.value.amount_krw == Decimal(1_737_654_544)
    assert result.value.as_of == AS_OF
    assert readers.tasks[0].fingerprint == task.fingerprint
    assert result.statement_comparison is not None
    assert result.statement_comparison.status == "matched"
    assert result.cell_review_audit is not None
    assert result.cell_review_audit.reason == "cell_checks_passed"


@pytest.mark.parametrize(("minimum", "status"), [(1_234_000, "match"), (1_234_001, "non_match")])
def test_threshold_uses_the_exact_amount(minimum: int, status: str) -> None:
    result = _inspect(_archive(DOCUMENT), Readers(), minimum=minimum)
    assert result.status == f"document_{status}"
    assert isinstance(result.value, CashValue)
    assert result.value.amount_krw == Decimal(1_234_000)


@pytest.mark.parametrize(
    ("wanted", "reason"),
    [
        ({"value": "9,876"}, "own_cell_header_reference"),
        ({"value": "9,876", "header": "2024연도(제7기)"}, "own_cell_column_period_mismatch"),
        ({"value": "5,000"}, "own_cell_row_mismatch"),
        ({"account": "자산총계", "value": "5,000"}, "own_cell_account_not_unique"),
        ({"header": "2024연도(제7기)"}, "own_cell_header_reference"),
        ({"period": "가. 재무상태표"}, "own_cell_period_reference"),
        ({"unit": "과목"}, "own_cell_unit_reference"),
    ],
)
def test_wrong_selection_keeps_the_hold(wanted: dict[str, str], reason: str) -> None:
    result = _inspect(_archive(DOCUMENT), Readers(wanted))
    assert result.status == "needs_review"
    assert result.cell_review_audit is not None
    assert result.cell_review_audit.reason == reason


def test_disagreeing_sessions_keep_the_hold() -> None:
    result = _inspect(_archive(DOCUMENT), Readers(second={"value": 0}))
    assert result.status == "needs_review"
    assert result.cell_review_audit is not None
    assert result.cell_review_audit.reason == "cell_agents_disagree"


@pytest.mark.parametrize(
    ("original", "changed", "count", "reason"),
    [
        # The header term and the declared closing date must identify the same column.
        ("2025연도(제8기)", "2025연도(제9기)", 1, "own_cell_column_period_mismatch"),
        ("2025연도(제8기)", "2023연도(제8기)", 1, "own_cell_column_period_mismatch"),
        ("제8기 2025년 12월 31일 현재", "제8기 2025년 11월 30일 현재", 1, "period_not_declared"),
        ("가. 재무상태표", "가. 연결 재무상태표", 1, "own_cell_other_statement"),
        ("<P>가. 재무상태표</P>", "", 1, "own_cell_statement_title"),
        ("주식회사 가람", "주식회사 다름", 1, "own_cell_issuer_mismatch"),
        ("(단위 : 천원)", "(단위 : USD)", 1, "own_cell_unit_conflict"),
        ("(단위 : 천원)", "", 1, "own_cell_unit_not_declared"),
        ("<TD>1,234</TD>", '<TD ACONTEXT="PFY">1,234</TD>', 1, "own_cell_markup"),
        ("<TD>1,234</TD>", "<TD>-</TD>", 1, "own_cell_amount"),
        # The independently located closing balance must agree.
        ("Ⅵ. 기말의 현금</TD><TD>1,234", "Ⅵ. 기말의 현금</TD><TD>1,235", 1, "flow_mismatch"),
        ("나. 현금흐름표", "나. 연결현금흐름표", 1, "own_cell_cash_flow_missing"),
        ("기말의 현금", "제한된 기말의 현금", 1, "own_cell_cash_flow_missing"),
        (
            "2025년 1월 1일부터 2025년 12월 31일",
            "2025년 1월 1일부터 2025년 9월 30일",
            1,
            "flow_period",
        ),
    ],
)
def test_conflicting_source_keeps_the_hold(
    original: str, changed: str, count: int, reason: str
) -> None:
    assert original in DOCUMENT
    source = DOCUMENT.replace(original, changed, count)
    wanted: dict[str, str] = {}
    if "연도(" in changed:
        wanted["header"] = changed
    if "11월" in changed:
        wanted["period"] = "제8기 2025년 11월 30일 현재 제7기 2024년 12월 31일 현재"
    if "연결 재무" in changed or not changed or "USD" in changed:
        wanted["unit"] = "과목"
    if changed == "<TD>-</TD>":
        wanted["value"] = "-"
    result = _inspect(_archive(source), Readers(wanted))
    assert result.status == "needs_review"
    assert result.cell_review_audit is not None
    assert reason in result.cell_review_audit.reason


def test_different_flow_unit_keeps_the_hold() -> None:
    head, tail = DOCUMENT.split("나. 현금흐름표")
    source = head + "나. 현금흐름표" + tail.replace("(단위 : 천원)", "(단위 : 원)")
    result = _inspect(_archive(source), Readers())
    assert result.cell_review_audit is not None
    assert result.cell_review_audit.reason == "own_cell_cash_flow_unit"


@pytest.mark.parametrize("group", ["{XBRL}BS_C", "{XBRL}BS_S"])
def test_tagged_filings_are_never_offered_as_untagged(group: str) -> None:
    source = DOCUMENT.replace("<SECTION-1>", f"<P>{group}</P><SECTION-1>", 1)
    readers = Readers()
    result = _inspect(_archive(source), readers)
    assert result.status == "needs_review" and not readers.tasks


def test_known_period_conflict_stays_held() -> None:
    """The filing declares term 27 but labels its amount column term 26."""
    receipt = "20260323001293"
    archive = (FIXTURES / "cash/own-balance-format" / f"{receipt}.zip").read_bytes()
    with zipfile.ZipFile(io.BytesIO(archive)) as saved:
        document = saved.read(receipt + ".xml")
    corp_code = document.split(b'AREGCIK="')[1][:8].decode()
    readers = Readers(
        {
            "header": "제 26 (당) 기",
            "value": "1,871,985,610",
            "period": "제 27 기 2025년 12월 31일 현재",
            "unit": "(단위 : 원)",
        }
    )
    result = _inspect(archive, readers, receipt=receipt, corp_code=corp_code)
    assert isinstance(result.value, CashNeedsReview)
    assert result.cell_review_audit is not None
    assert result.cell_review_audit.reason == "own_cell_column_period_mismatch"


def test_prose_that_looks_like_a_tag_does_not_hide_the_statement() -> None:
    source = DOCUMENT.replace("<SECTION-1>", "<P><영화 제목> 배급</P><SECTION-1>", 1)
    assert find_own_review_area(source.encode()) is not None
    assert _inspect(_archive(source), Readers()).status == "document_match"
