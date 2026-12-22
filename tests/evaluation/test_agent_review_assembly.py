"""Synthetic held annual reports resolved by recorded two-session answers during assembly."""

import io
import json
import shutil
import zipfile
from datetime import date
from pathlib import Path
from typing import NotRequired, TypedDict

import pytest
from openpyxl import load_workbook

from dartness.cash.checkpoint import _snapshot as _snapshot_roster
from dartness.cash.workflows import universe
from dartness.disclosures.receipts import ensure_no_credential
from dartness.disclosures.responses import CollectionError
from dartness.universe_cash_runner import _scan_files
from scripts import assemble_cash_evaluation as assembly
from scripts import release_market_cash as release
from scripts.assemble_cash_evaluation import assemble_cash_evaluation
from scripts.cash_saved_result import read_saved_conditions
from scripts.prepare_cash_reviews import prepare_cash_reviews
from tests.evaluation.test_assemble_cash_evaluation import WithNoFiling, _Inputs, _run_inputs
from tests.evaluation.test_assembly_xbrl import _xbrl

AMOUNT = "700"


class _Review(TypedDict):
    previous_status: str
    previous_reason: str
    xbrl: str


class _Comparison(TypedDict):
    status: str


class _Report(TypedDict):
    amount_krw: str
    statement_comparison: _Comparison


class _Query(TypedDict):
    selected_report: _Report


class _Company(TypedDict):
    status: str
    agent_review: _Review
    query_result: _Query


class _Survey(TypedDict):
    counts: dict[str, int]
    companies: list[_Company]


class _Summary(TypedDict):
    reviewed: int
    confirmed: int


class _Assembly(TypedDict):
    agent_reviews: NotRequired[_Summary]


class _Assembled(TypedDict):
    survey: _Survey
    assembly: _Assembly


def _statement(year: int, flow: str) -> str:
    """An own statement whose term and year labels the ordinary extractor does not support."""
    head = f"<TR><TH>과목</TH><TH>{year}연도(제9기)</TH><TH>{year - 1}연도(제8기)</TH></TR>"
    unit = "<TABLE><TR><TD>HD건설기계</TD><TD>(단위 : 원)</TD></TR></TABLE>"
    return (
        '<SECTION-1><TITLE AASSOCNOTE="D-0-3-0-0">III. 재무에 관한 사항</TITLE>'
        '<SECTION-2><TITLE AASSOCNOTE="D-0-3-4-0">4. 재무제표</TITLE><P>재무상태표</P>'
        f"<P>제9기 {year}년 12월 31일 현재 제8기 {year - 1}년 12월 31일 현재</P>{unit}"
        f"<TABLE>{head}<TR><TD>현금및현금성자산</TD><TD>{AMOUNT}</TD><TD>600</TD></TR></TABLE>"
        f"<P>현금흐름표</P><P>제9기 {year}년 1월 1일부터 {year}년 12월 31일까지</P>{unit}"
        f"<TABLE>{head}<TR><TD>기말의 현금</TD><TD>{flow}</TD><TD>600</TD></TR></TABLE>"
        "</SECTION-2></SECTION-1>"
    )


class Untagged(WithNoFiling):
    """Companies 1 and 2 publish no tagged group; optional XBRL confirms or contradicts them."""

    def __init__(self, xbrl: str | None = AMOUNT, flow: str = AMOUNT) -> None:
        super().__init__()
        self.xbrl, self.flow = xbrl, flow

    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        year = self.today.year - 1
        if endpoint == "fnlttXbrl.xml":
            self.calls.append((endpoint, dict(params)))
            if self.xbrl is None:
                return b"<result><status>013</status><message>none</message></result>"
            number = int(params["rcept_no"]) - int(self.original_receipt) + 1
            return _xbrl(f"{number:08}", year, self.xbrl)
        payload = super().fetch(endpoint, params)
        if endpoint != "document.xml":
            return payload
        name = params["rcept_no"] + ".xml"
        with zipfile.ZipFile(io.BytesIO(payload)) as saved:
            before, rest = saved.read(name).decode().split("<TABLE-GROUP")
        after = rest.split("</TABLE-GROUP>")[1]
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr(name, before + _statement(year, self.flow) + after)
        return stream.getvalue()


def _answers(packets: Path, folder: Path, year: int, **wanted: str) -> Path:
    """Write what a parent records after two sessions read each packet."""
    folder.mkdir()
    texts = {
        "account": "현금및현금성자산",
        "header": f"{year}연도(제9기)",
        "value": AMOUNT,
        "period": f"제9기 {year}년 12월 31일 현재 제8기 {year - 1}년 12월 31일 현재",
        "unit": "(단위 : 원)",
        **wanted,
    }
    for packet in packets.iterdir():
        data = json.loads((packet / "task.json").read_bytes())
        ids = {
            key: next(node["id"] for node in data["nodes"] if node["text"] == text)
            for key, text in texts.items()
        }
        response = json.dumps(
            {
                "task_sha256": data["task_sha256"],
                "decision": "select",
                "selection": ids,
                "reason": "synthetic",
            }
        )
        record = {"format": "recorded-subagents-v1", "task_sha256": data["task_sha256"]}
        for role in ("proposer", "reviewer"):
            record[role] = {
                "session_id": f"{packet.name}-{role}",
                "provider": "synthetic",
                "response": response,
            }
        (folder / f"{packet.name}.json").write_text(json.dumps(record))
    return folder


def _prepared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: Untagged,
    minimum: str = AMOUNT,
) -> tuple[_Inputs, Path]:
    data = _run_inputs(tmp_path, monkeypatch, include_review=True, source=source, minimum=minimum)
    packets = tmp_path / "packets"
    found = prepare_cash_reviews(
        data.root, data.pin, data.history_start, (data.first, data.second), packets
    )
    # Company 3 has no periodic filing, so there is nothing for an agent to read.
    assert found["held"] == 3
    assert {path.name for path in packets.iterdir()} == {"00000001", "00000002"}
    return data, packets


def _assemble(data: _Inputs, output: Path, *reviews: Path, m1_evidence: bool = False) -> _Assembled:
    assemble_cash_evaluation(
        data.root,
        data.pin,
        data.history_start,
        (data.first, data.second),
        output,
        m1_evidence=m1_evidence,
        require_complete=False,
        review_folders=reviews,
    )
    saved: _Assembled = json.loads((output / "report.json").read_bytes())
    return saved


def _snapshot(*folders: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for folder in folders for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize(("minimum", "status"), [("700", "match"), ("701", "non_match")])
def test_checked_answers_release_holds_without_changing_saved_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minimum: str, status: str
) -> None:
    data, packets = _prepared(tmp_path, monkeypatch, Untagged(), minimum)
    before = _snapshot(data.root, data.first, data.second)
    plain = _assemble(data, tmp_path / "plain")
    assert plain["survey"]["counts"]["needs_review"] == 3
    assert "agent_reviews" not in plain["assembly"]

    reviews = _answers(packets, tmp_path / "reviews", data.execution_date.year - 1)
    result = _assemble(data, tmp_path / "reviewed", reviews)
    survey = result["survey"]
    assert survey["counts"][f"document_{status}"] == 2
    assert survey["counts"]["needs_review"] == 1
    summary = result["assembly"]["agent_reviews"]
    assert (summary["reviewed"], summary["confirmed"]) == (2, 2)
    for row in survey["companies"][:2]:
        assert row["agent_review"]["previous_status"] == "needs_review"
        assert "missing_or_ambiguous_balance_group" in row["agent_review"]["previous_reason"]
        assert row["agent_review"]["xbrl"] == "checked"
        report = row["query_result"]["selected_report"]
        assert report["amount_krw"] == AMOUNT
        assert report["statement_comparison"]["status"] == "matched"
    book = load_workbook(tmp_path / "reviewed/matches.xlsx")
    comments = [cell.comment.text for cell in book.worksheets[0]["B"] if cell.comment]
    assert len(comments) == (2 if status == "match" else 0)
    assert all("에이전트가 찾음" in text for text in comments)
    assert _snapshot(data.root, data.first, data.second) == before


@pytest.mark.parametrize("problem", ["value", "sessions_disagree", "other_task"])
def test_rejected_answers_leave_the_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    data, packets = _prepared(tmp_path, monkeypatch, Untagged())
    year = data.execution_date.year - 1
    wanted = {"value": "600", "header": f"{year - 1}연도(제8기)"} if problem == "value" else {}
    reviews = _answers(packets, tmp_path / "reviews", year, **wanted)
    if problem == "sessions_disagree":
        for path in reviews.iterdir():
            record = json.loads(path.read_bytes())
            answer = json.loads(record["reviewer"]["response"])
            answer["selection"]["value"] += 1
            record["reviewer"]["response"] = json.dumps(answer)
            path.write_text(json.dumps(record))
    if problem == "other_task":
        first, second = (reviews / f"0000000{n}.json" for n in (1, 2))
        first.rename(reviews / "swap")
        second.rename(first)
        (reviews / "swap").rename(second)
    result = _assemble(data, tmp_path / "output", reviews)
    assert result["survey"]["counts"]["needs_review"] == 3
    assert result["assembly"]["agent_reviews"]["confirmed"] == 0


@pytest.mark.parametrize(("xbrl", "flow"), [("701", AMOUNT), (AMOUNT, "701")])
def test_another_source_with_a_different_amount_keeps_the_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, xbrl: str, flow: str
) -> None:
    data, packets = _prepared(tmp_path, monkeypatch, Untagged(xbrl, flow))
    reviews = _answers(packets, tmp_path / "reviews", data.execution_date.year - 1)
    result = _assemble(data, tmp_path / "output", reviews)
    assert result["survey"]["counts"]["needs_review"] == 3


@pytest.mark.parametrize("problem", ["not_held", "session", "name"])
def test_unbound_records_stop_assembly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    data, packets = _prepared(tmp_path, monkeypatch, Untagged())
    reviews = _answers(packets, tmp_path / "reviews", data.execution_date.year - 1)
    first = reviews / "00000001.json"
    if problem == "not_held":
        first.rename(reviews / "00000009.json")
        match = "company_not_held"
    elif problem == "session":
        record = json.loads(first.read_bytes())
        record["reviewer"]["session_id"] = "00000002-proposer"
        first.write_text(json.dumps(record))
        match = "session_reused"
    else:
        shutil.copy(first, reviews / "notes.txt")
        match = "unexpected_or_duplicate"
    output = tmp_path / "output"
    with pytest.raises(ValueError, match=match):
        _assemble(data, output, reviews)
    assert not output.exists()


@pytest.mark.parametrize("captured", [True, False])
@pytest.mark.parametrize("xbrl", [AMOUNT, None])
def test_release_audit_needs_the_xbrl_reply_but_plain_assembly_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, xbrl: str | None, captured: bool
) -> None:
    """Batches saved before this rule have no XBRL reply for a held own statement."""
    if not captured:
        monkeypatch.setattr(universe, "review_xbrl", lambda *_: None)
    data, packets = _prepared(tmp_path, monkeypatch, Untagged(xbrl), "701")
    reviews = _answers(packets, tmp_path / "reviews", data.execution_date.year - 1)
    run = release.MarketRun(
        data.root,
        data.pin,
        (data.first, data.second),
        data.history_start,
        data.execution_date,
        36,
        701,
        data.root,
        data.pin,
        (),
        data.root,
        reviews=(reviews,),
    )
    checkpoint = release._checkpoint(data.root, data.pin)
    current = _snapshot_roster(checkpoint["universe"])
    report = json.loads((data.root / "report.json").read_bytes())
    saved = read_saved_conditions(report["survey"], report["intake"])
    settings = assembly._Run(
        {},
        saved.minimum,
        saved.query,
        run.start,
        require_complete=True,
        m1_evidence=True,
        xbrl_recheck=checkpoint.get("xbrl_recheck") is True,
    )
    entries: list[dict[str, object]] = []
    closing = assembly._observed(
        json.loads((data.second / "slice.json").read_bytes())["updated_at"], date.today()
    )
    list(release._direct(run, current, settings, closing, entries, False))
    states = {row["corp_code"]: row["status"] for row in entries}
    expected = "document_non_match" if captured else "needs_review"
    assert states["00000001"] == states["00000002"] == expected

    plain = _assemble(data, tmp_path / "plain", reviews)
    rows = plain["survey"]["companies"][:2]
    assert {row["status"] for row in rows} == {"document_non_match"}
    assert {row["agent_review"]["xbrl"] for row in rows} == {
        "checked" if captured else "not_captured"
    }


@pytest.mark.parametrize("message", ["secret-key", "&#115;ecret-key"])
def test_absent_xbrl_reply_is_still_scanned_for_credentials(message: str) -> None:
    name = "raw/api-00001-fnlttXbrl.xml.zip"
    clean = b"<result><status>013</status><message>none</message></result>"
    ensure_no_credential("", _scan_files(name, clean), "secret-key")
    leaked = clean.replace(b"none", message.encode())
    with pytest.raises(CollectionError, match="credential_in_output"):
        ensure_no_credential("", _scan_files(name, leaked), "secret-key")
