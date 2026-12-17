"""Approved latest-period acquisition; synthetic, not new disclosure accuracy evidence."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from dartness.cash.checkpoint import CashCheckpoint
from dartness.cash.contract import CashBasis, CashValue
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.workflows.latest import BodyObservation, latest_period_rows, query_latest_cash
from dartness.cash.workflows.survey import CashSurveySources
from dartness.cash.workflows.universe import collect_universe_cash
from dartness.disclosures.history import FilingHistory
from dartness.disclosures.types import Disclosure
from dartness.query.contract import QueryRun, SnapshotRequest
from tests.cash.workflows.test_latest_cash import CORP, body, history_for, request, synthetic
from tests.cash.workflows.test_universe_cash import Sources


def test_unrelated_old_archive_is_not_required_but_default_contract_stays_strict() -> None:
    old, current = synthetic(False), synthetic(True)
    history = history_for((old.disclosure, current.disclosure))
    args: tuple[
        QueryRun,
        str,
        CashBasis,
        Decimal,
        FilingHistory,
        tuple[StoredCashReport, ...],
        tuple[BodyObservation, ...],
    ] = (request(None), CORP, "separate", Decimal(650), history, (current,), (body(current),))
    full = query_latest_cash(*args)
    assert full.reason == "periodic_source_set_incomplete_or_duplicate"
    result = query_latest_cash(*args, latest_period_only=True)
    assert result.status == "document_match" and result.reason is None
    assert result.report is not None and result.report.value is not None
    assert result.report.disclosure.receipt == current.disclosure.receipt
    assert result.to_dict()["run_scope"] == "captured_history_latest_period_family"


def test_recent_old_period_correction_cannot_replace_newer_financial_period() -> None:
    old, current = synthetic(False), synthetic(True)
    corrected_old = replace(
        old.disclosure,
        report_name="[기재정정]사업보고서 (2025.12)",
        filed_on=current.disclosure.filed_on.replace(day=20),
        receipt="20261120000001",
    )
    assert latest_period_rows((corrected_old, current.disclosure)) == (current.disclosure,)
    corrected_current = replace(
        current.disclosure, report_name="[기재정정]분기보고서 (2026.09)", receipt="20261120000002"
    )
    assert latest_period_rows((old.disclosure, current.disclosure, corrected_current)) == (
        current.disclosure,
        corrected_current,
    )


@pytest.mark.parametrize(
    "title", ["[첨부정정]사업보고서 (2025.12)", "[첨부추가]반기보고서 (2026.06)"]
)
def test_older_attachments_are_excluded_only_from_latest_period_downloads(title: str) -> None:
    current = synthetic(True)
    attachment = replace(
        current.disclosure,
        report_name=title,
        receipt="20261120000001",
        filed_on=date(2026, 11, 20),
    )
    history = history_for((attachment, current.disclosure))
    basis: CashBasis = "separate"
    args = (CORP, basis, Decimal(650), history, (current,), (body(current),))
    result = query_latest_cash(request(None), *args, latest_period_only=True)
    assert result.status == "document_match" and result.reason is None
    assert result.report is not None and isinstance(result.report.value, CashValue)
    assert result.report.value.as_of == date(2026, 9, 30)
    assert result.report.value.amount_krw == Decimal(700)
    assert result.history.replay(result.request.run.executed_at).items == (
        current.disclosure,
        attachment,
    )
    for run in (request(None), request()):
        blocked = query_latest_cash(run, *args)
        assert blocked.status == "needs_review" and blocked.reason == "unsupported_periodic_filing"


@pytest.mark.parametrize(
    "title",
    [
        "[첨부정정]반기보고서 (2026.09)",
        "[첨부추가]분기보고서 (2026.10)",
        "[첨부정정]사업보고서 (2025.13)",
        "[첨부추가]사업보고서 (2025.00)",
        "[첨부정정]사업보고서 (0000.12)",
        "[첨부정정]사업보고서 (2025.1)",
        "[첨부정정]사업보고서 (2025.12) 부록",
        "[기재정정][첨부정정]사업보고서 (2025.12)",
        "[첨부삭제]사업보고서 (2025.12)",
    ],
)
def test_ambiguous_attachment_cannot_pass_latest_period_filter(title: str) -> None:
    current = synthetic(True).disclosure
    attachment = replace(current, report_name=title, receipt="20261120000001")
    with pytest.raises(ValueError, match="unsupported_periodic_filing"):
        latest_period_rows((attachment, current))


def test_attachment_without_supported_periodic_filing_requires_review() -> None:
    attachment = replace(synthetic(False).disclosure, report_name="[첨부정정]사업보고서 (2025.12)")
    with pytest.raises(ValueError, match="unsupported_periodic_filing"):
        latest_period_rows((attachment,))


@pytest.mark.parametrize("title", ["철회신고서", "정정명령", "제출요구"])
def test_older_attachment_does_not_hide_a_withdrawal_or_order(title: str) -> None:
    current = synthetic(True).disclosure
    attachment = replace(
        current, report_name="[첨부정정]사업보고서 (2025.12)", receipt="20261120000001"
    )
    order = replace(current, report_name=title, receipt="20261120000002")
    with pytest.raises(ValueError, match="withdrawal_or_order_requires_review"):
        latest_period_rows((attachment, current, order))


def test_separate_insider_plan_withdrawal_does_not_block_cash_review() -> None:
    current = synthetic(True)
    notice = replace(
        current.disclosure,
        receipt="20261120000001",
        filed_on=date(2026, 11, 20),
        report_name="임원ㆍ주요주주특정증권등거래계획철회보고서",
    )
    history = history_for((current.disclosure, notice))
    for latest_period_only in (False, True):
        result = query_latest_cash(
            request(None),
            CORP,
            "separate",
            Decimal(650),
            history,
            (current,),
            (body(current),),
            latest_period_only=latest_period_only,
        )
        assert result.status == "document_match"
        assert result.report is not None and result.report.disclosure == current.disclosure
        assert notice in result.history.replay(result.request.run.executed_at).items


@pytest.mark.parametrize(
    "title",
    [
        "[기재정정]임원ㆍ주요주주특정증권등거래계획철회보고서",
        "임원ㆍ주요주주특정증권등거래계획철회보고서 및 분기보고서 철회",
        "분기보고서 철회 (2026.09)",
    ],
)
def test_only_the_confirmed_separate_withdrawal_title_can_pass(title: str) -> None:
    current = synthetic(True).disclosure
    notice = replace(current, receipt="20261120000001", report_name=title)
    with pytest.raises(ValueError, match="withdrawal_or_order_requires_review"):
        latest_period_rows((current, notice))


@pytest.mark.parametrize("remarks", ["철", "코연철"])
def test_withdrawn_periodic_filing_never_sets_cash_even_with_a_separate_notice(
    remarks: str,
) -> None:
    older, current = synthetic(False), synthetic(True)
    withdrawn = replace(current.disclosure, remarks=remarks)
    separate_notice = replace(
        current.disclosure,
        receipt="20261120000001",
        filed_on=date(2026, 11, 20),
        report_name="임원ㆍ주요주주특정증권등거래계획철회보고서",
    )
    history = history_for((older.disclosure, withdrawn, separate_notice))
    for latest_period_only in (False, True):
        result = query_latest_cash(
            request(None),
            CORP,
            "separate",
            Decimal(650),
            history,
            (older, replace(current, disclosure=withdrawn)),
            (body(older), body(current)),
            latest_period_only=latest_period_only,
        )
        assert result.status == "needs_review"
        assert result.reason == "withdrawal_or_order_requires_review"
        assert result.report is None


@pytest.mark.parametrize("mode", ["missing", "corrupt", "body", "missing_correction"])
def test_newest_source_failure_never_returns_an_older_amount(mode: str) -> None:
    old, current = synthetic(False), synthetic(True)
    rows: tuple[Disclosure, ...] = (old.disclosure, current.disclosure)
    reports = (current,)
    bodies: tuple[BodyObservation, ...] = (body(current),)
    if mode == "missing":
        reports = (old,)
    elif mode == "corrupt":
        reports = (replace(current, archive=b"broken"),)
    elif mode == "body":
        bodies = ()
    else:
        rows += (
            replace(
                current.disclosure,
                receipt="20261120000002",
                report_name="[기재정정]분기보고서 (2026.09)",
            ),
        )
    result = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history_for(rows),
        reports,
        bodies,
        latest_period_only=True,
    )
    assert result.status == "needs_review" and result.report is None


def test_as_of_mode_cannot_claim_latest_period_scope() -> None:
    current = synthetic(True)
    with pytest.raises(ValueError, match="latest_period_scope_requires_latest_mode"):
        query_latest_cash(
            request(),
            CORP,
            "separate",
            Decimal(650),
            history_for((current.disclosure,)),
            (current,),
            (body(current),),
            latest_period_only=True,
        )


class WithOldSource(Sources):
    def __init__(self, older_prefix: str = "[기재정정]") -> None:
        super().__init__()
        self.current_receipt = self.rows["list"][0]["rcept_no"]
        self.old_receipt = str(int(self.current_receipt) + 1)
        old = {
            **self.rows["list"][0],
            "rcept_no": self.old_receipt,
            "report_nm": f"{older_prefix}사업보고서 ({self.today.year - 2}.12)",
        }
        self.rows["list"].append(old)
        self.rows["total_count"] = 2
        self.payloads["list.json"] = json.dumps(self.rows).encode()

    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "document.xml" and params["rcept_no"] != self.current_receipt:
            raise AssertionError("Unrelated old archive must not be downloaded")
        return super().fetch(endpoint, params)


@pytest.mark.parametrize("older_prefix", ["[기재정정]", "[첨부정정]"])
def test_latest_collection_skips_old_download_and_replays_the_same_scope(
    tmp_path: Path, older_prefix: str
) -> None:
    source = WithOldSource(older_prefix)
    plan = replace(source.plan(), max_reports_per_company=1)
    with CashCheckpoint(tmp_path / "parent", plan, clock=lambda: datetime.now(UTC)) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.api_requests == 6 and result.web_requests == 1
        assert result.survey.counts["document_match"] == 1
        saved = state.sources["00000001"]
        assert isinstance(saved, CashSurveySources)
        assert saved.latest_period_only is True
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child",
        plan,
        clock=lambda: datetime.now(UTC),
        resume_from=tmp_path / "parent",
        expected_sha256=pin,
    ) as state:
        # Checkpoint loader must accept exactly the scoped original, not demand old ZIPs.
        saved = state.sources["00000001"]
        assert isinstance(saved, CashSurveySources)
        assert saved.latest_period_only is True
        assert len(saved.reports) == 1
        assert {row.receipt for row in saved.history.replay(datetime.now(UTC)).items} == {
            source.current_receipt,
            source.old_receipt,
        }
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.survey.entries[0].status == "document_match"
        calls = [p for e, p in source.calls if e == "document.xml"]
        assert calls == [{"rcept_no": source.current_receipt}]


def test_as_of_collection_keeps_all_sources_requirement() -> None:
    source = WithOldSource()
    plan = replace(
        source.plan(),
        request=SnapshotRequest("cash", "as_of", 12, source.today),
        max_reports_per_company=1,
    )
    result = collect_universe_cash(plan, fetch=source.fetch, web=source.web)
    assert result.survey.counts["needs_review"] == 1
    assert not any(e == "document.xml" for e, p in source.calls)


def comparison_only(archive: bytes, receipt: str, current_year: int) -> bytes:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        raw = source.read(receipt + ".xml").decode()
    # Keep the native cover, remove the explicitly current column from both tables.
    label = "제10기3분기말" if "분기보고서" in raw else "제9기"
    end = f"{current_year}.09.30" if "분기보고서" in raw else f"{current_year}.12.31"
    raw = raw.replace(f"<TR><TD>{label} {end} 현재</TD></TR>", "")
    raw = raw.replace(f"<TH>{label}</TH>", "").replace("<TD>700</TD>", "")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        target.writestr(receipt + ".xml", raw)
    return out.getvalue()


def test_comparison_column_requires_full_sources_instead_of_certifying_latest() -> None:
    old, current = synthetic(False), synthetic(True)
    current = replace(
        current, archive=comparison_only(current.archive, current.disclosure.receipt, 2026)
    )
    history = history_for((old.disclosure, current.disclosure))
    guarded = query_latest_cash(
        request(None),
        CORP,
        "separate",
        Decimal(650),
        history,
        (current,),
        (body(current),),
        latest_period_only=True,
    )
    assert guarded.report is None and guarded.reason == "latest_period_current_column_required"
    full = query_latest_cash(
        request(None), CORP, "separate", Decimal(650), history, (old, current), (body(current),)
    )
    assert full.status == "document_non_match"  # Latest publication's explicit comparison is 600.


def test_comparison_only_collection_fetches_missing_old_source_before_deciding() -> None:
    source = WithOldSource()
    source.payloads["document.xml"] = comparison_only(
        source.payloads["document.xml"], source.current_receipt, source.today.year - 1
    )

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "document.xml" and params["rcept_no"] == source.old_receipt:
            source.calls.append((endpoint, dict(params)))
            return b"invalid old archive"
        return source.fetch(endpoint, params)

    plan = replace(source.plan(), request=SnapshotRequest("cash", "latest", 36))
    result = collect_universe_cash(plan, fetch=fetch, web=source.web)
    assert any(e == "document.xml" and p["rcept_no"] == source.old_receipt for e, p in source.calls)
    assert result.survey.counts["needs_review"] == 1
    assert result.survey.counts["document_match"] == 0


def test_comparison_only_fallback_keeps_older_attachment_on_hold() -> None:
    source = WithOldSource("[첨부추가]")
    source.payloads["document.xml"] = comparison_only(
        source.payloads["document.xml"], source.current_receipt, source.today.year - 1
    )
    plan = replace(source.plan(), request=SnapshotRequest("cash", "latest", 36))
    result = collect_universe_cash(plan, fetch=source.fetch, web=source.web)
    assert result.survey.counts["needs_review"] == 1
    assert result.survey.entries[0].reason == "unsupported_periodic_filing"
    assert [p["rcept_no"] for e, p in source.calls if e == "document.xml"] == [
        source.current_receipt
    ]


@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("철 회신고서", "withdrawal_or_order_requires_review"),
        ("정정 명령", "withdrawal_or_order_requires_review"),
        ("제출 요구", "withdrawal_or_order_requires_review"),
        ("[기재정정]주주총회소집결의 (임시주주총회-철 회)", "withdrawal_or_order_requires_review"),
        ("[기재정정]분기 보고서 (2026.09)", "unsupported_periodic_filing"),
        ("사업 보고서제출기한연장신고서 (2025.12)", "unsupported_periodic_filing"),
    ],
)
def test_spaced_warning_cannot_be_ignored_or_normalized_into_a_known_notice(
    title: str, reason: str
) -> None:
    current = synthetic(True)
    notice = replace(current.disclosure, receipt="20261120000001", report_name=title)
    for latest_period_only in (False, True):
        result = query_latest_cash(
            request(None),
            CORP,
            "separate",
            Decimal(650),
            history_for((current.disclosure, notice)),
            (current,),
            (body(current),),
            latest_period_only=latest_period_only,
        )
        assert result.status == "needs_review" and result.reason == reason
        assert result.report is None
