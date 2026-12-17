"""Synthetic same-run interruptions; these fixtures are not independent DART evaluations."""

import io
import json
import zipfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from openpyxl import load_workbook

from dartness.cash.checkpoint import CashCheckpoint, CheckpointError
from dartness.cash.workflows.survey import write_cash_survey_workbook
from dartness.cash.workflows.universe import collect_universe_cash
from tests.cash.workflows.test_universe_cash import Sources


class ThreeCompanies(Sources):
    """Adapt the existing 700 KRW synthetic report to three distinct identities."""

    def __init__(self) -> None:
        super().__init__()
        self.original_receipt = self.rows["list"][0]["rcept_no"]

    def receipt(self, number: int) -> str:
        return str(int(self.original_receipt) + number - 1)

    def fetch(self, endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json":
            self.calls.append((endpoint, dict(params)))
            number = int(params["corp_code"])
            data = json.loads(self.payloads["list.json"])
            data["list"][0].update(
                corp_code=f"{number:08}",
                stock_code=f"{number}0000{number}",
                corp_cls={1: "Y", 2: "K", 3: "N"}[number],
                rcept_no=self.receipt(number),
            )
            return json.dumps(data).encode()
        if endpoint == "document.xml":
            self.calls.append((endpoint, dict(params)))
            number = int(params["rcept_no"]) - int(self.original_receipt) + 1
            with zipfile.ZipFile(io.BytesIO(self.payloads["document.xml"])) as archive:
                body = archive.read(archive.namelist()[0])
            body = body.replace(b"00000001", f"{number:08}".encode()).replace(
                self.original_receipt.encode(), self.receipt(number).encode()
            )
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr(self.receipt(number) + ".xml", body)
            return stream.getvalue()
        if endpoint == "fnlttSinglAcntAll.json":
            self.calls.append((endpoint, dict(params)))
            number = int(params["corp_code"])
            return json.dumps(
                {
                    "status": "000",
                    "list": [
                        {
                            "corp_code": params["corp_code"],
                            "rcept_no": self.receipt(number),
                            "bsns_year": params["bsns_year"],
                            "reprt_code": params["reprt_code"],
                            "sj_div": "BS",
                            "account_id": "ifrs-full_CashAndCashEquivalents",
                            "account_nm": "현금및현금성자산",
                            "currency": "KRW",
                            "thstrm_amount": "700",
                        }
                    ],
                }
            ).encode()
        return super().fetch(endpoint, params)

    def web(self, url: str) -> bytes:
        self.web_calls.append(url)
        receipt = parse_qs(urlsplit(url).query)["rcpNo"][0]
        number = int(receipt) - int(self.original_receipt) + 1
        return (
            self.payloads["body"]
            .replace(b"00000001", f"{number:08}".encode())
            .replace(self.original_receipt.encode(), receipt.encode())
        )


def now() -> datetime:
    return datetime.now(UTC)


def test_saved_source_then_next_batch_completes_without_repeating_downloads(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = source.plan()
    previous = None
    pin = None
    for index, count in enumerate((1, 2, 3)):
        root = tmp_path / f"step-{index}"
        with CashCheckpoint(
            root, plan, clock=now, resume_from=previous, expected_sha256=pin
        ) as state:
            result = collect_universe_cash(
                plan, fetch=source.fetch, web=source.web, checkpoint=state
            )
            pin = state.digest
            assert len(state.sources) == count
            assert state.audit()["sources_pending"] == 3 - count
            assert result.survey.counts["document_match"] == count
            assert result.survey.counts["not_processed"] == 3 - count
            assert result.api_requests == 4 + 2 * count
        previous = root
    assert len([1 for e, _ in source.calls if e == "corpCode.xml"]) == 1
    assert len([1 for e, _ in source.calls if e == "company.json"]) == 3
    assert len([1 for e, _ in source.calls if e == "document.xml"]) == 3
    assert result.survey.all_targets_processed is True
    output = tmp_path / "all.xlsx"
    write_cash_survey_workbook(result.survey, output)
    sheet = load_workbook(output).worksheets[0]
    assert [sheet.cell(r, 2).value for r in (3, 4, 5)] == [0.000007] * 3


def test_hard_interruption_reserves_request_and_reuses_prior_company(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_companies=2)
    root = tmp_path / "first"

    def interrupted(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "list.json" and params["corp_code"] == "00000002":
            raise KeyboardInterrupt()
        return source.fetch(endpoint, params)

    with CashCheckpoint(root, plan, clock=now) as state:
        with pytest.raises(KeyboardInterrupt):
            collect_universe_cash(plan, fetch=interrupted, web=source.web, checkpoint=state)
        pin = state.digest
        assert set(state.sources) == {"00000001"}
        assert (
            state.api_reserved == 7
        )  # Four universe + two first-company + reserved interrupted call.
    before = len(source.calls)
    with CashCheckpoint(
        tmp_path / "second", plan, clock=now, resume_from=root, expected_sha256=pin
    ) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.survey.counts["document_match"] == 3
        assert state.api_reserved == 11
    assert not any(e in ("corpCode.xml", "company.json") for e, _ in source.calls[before:])
    assert not any(
        e == "list.json" and p["corp_code"] == "00000001" for e, p in source.calls[before:]
    )


def test_pinned_metadata_blob_and_symlink_tampering_fail_before_network(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = source.plan()
    root = tmp_path / "source"
    with CashCheckpoint(root, plan, clock=now) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
    metadata = root / "checkpoint.json"
    saved = metadata.read_bytes()
    metadata.write_bytes(saved + b" ")
    before = len(source.calls)
    with pytest.raises(CheckpointError, match="external_hash_mismatch"):
        with CashCheckpoint(
            tmp_path / "bad-meta", plan, clock=now, resume_from=root, expected_sha256=pin
        ):
            pytest.fail("must not load changed metadata")
    metadata.write_bytes(saved)
    blob = next((root / "blobs").iterdir())
    original = blob.read_bytes()
    blob.write_bytes(original + b"changed")
    with pytest.raises(CheckpointError, match="hash_mismatch"):
        with CashCheckpoint(
            tmp_path / "bad-blob", plan, clock=now, resume_from=root, expected_sha256=pin
        ):
            pytest.fail("must not load changed raw source")
    blob.unlink()
    outside = tmp_path / "outside"
    outside.write_bytes(original)
    blob.symlink_to(outside)
    with pytest.raises(CheckpointError, match="regular_file"):
        with CashCheckpoint(
            tmp_path / "bad-link", plan, clock=now, resume_from=root, expected_sha256=pin
        ):
            pytest.fail("must not follow raw source symlink")
    assert len(source.calls) == before


def test_changed_query_code_day_or_budget_does_not_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    plan = source.plan()
    root = tmp_path / "source"
    with CashCheckpoint(root, plan, clock=now) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
    for index, changed in enumerate(
        (
            replace(plan, scope="consolidated"),
            replace(plan, max_reports_per_company=7),
            replace(plan, max_api_requests=5),
        )
    ):
        with pytest.raises(CheckpointError):
            with CashCheckpoint(
                tmp_path / f"wrong-{index}",
                changed,
                clock=now,
                resume_from=root,
                expected_sha256=pin,
            ):
                pytest.fail("changed inputs must not start a query")
    with pytest.raises(CheckpointError, match="same_execution_day"):
        with CashCheckpoint(
            tmp_path / "tomorrow",
            plan,
            clock=lambda: now() + timedelta(days=1),
            resume_from=root,
            expected_sha256=pin,
        ):
            pytest.fail("new day must not resume")
    import dartness.cash.checkpoint as module

    monkeypatch.setattr(module, "code_fingerprint", lambda: "f" * 64)
    with pytest.raises(CheckpointError, match="condition_or_code_changed"):
        with CashCheckpoint(
            tmp_path / "new-code", plan, clock=now, resume_from=root, expected_sha256=pin
        ):
            pytest.fail("new code must not reuse old progress")


def test_cumulative_budget_can_be_extended_explicitly_without_reset(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_api_requests=6)
    root = tmp_path / "first"
    with CashCheckpoint(root, plan, clock=now) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
        assert state.api_reserved == 6
    grown = replace(plan, max_api_requests=10)
    with CashCheckpoint(
        tmp_path / "second", grown, clock=now, resume_from=root, expected_sha256=pin
    ) as state:
        result = collect_universe_cash(grown, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.api_requests == 8
        assert state.audit()["api_reserved_this_attempt"] == 2


def test_same_root_and_missing_external_pin_are_rejected(tmp_path: Path) -> None:
    source = ThreeCompanies()
    root = tmp_path / "owned"
    with CashCheckpoint(root, source.plan(), clock=now):
        with pytest.raises(CheckpointError, match="unused_checkpoint"):
            with CashCheckpoint(root, source.plan(), clock=now):
                pytest.fail("only one owner")
    with pytest.raises(CheckpointError, match="source_and_external_digest"):
        with CashCheckpoint(tmp_path / "unpinned", source.plan(), clock=now, resume_from=root):
            pytest.fail("self-declared checkpoint hashes are insufficient")


def test_financial_api_response_is_revalidated_without_a_second_call(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), financial_api_business_year=str(source.today.year - 1))
    root = tmp_path / "first"
    with CashCheckpoint(root, plan, clock=now) as state:
        first = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
        assert first.api_requests == 7
    with CashCheckpoint(
        tmp_path / "second", plan, clock=now, resume_from=root, expected_sha256=pin
    ) as state:
        second = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert second.api_requests == 10
        assert second.survey.counts["document_match"] == 2
    calls = [p["corp_code"] for e, p in source.calls if e == "fnlttSinglAcntAll.json"]
    assert calls == ["00000001", "00000002"]


def test_storage_failure_does_not_turn_into_a_financial_needs_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ThreeCompanies()
    with CashCheckpoint(tmp_path / "first", source.plan(), clock=now) as state:

        def failed(payload: bytes) -> str:
            raise CheckpointError("synthetic_disk_failure")

        monkeypatch.setattr(state, "_blob", failed)
        with pytest.raises(CheckpointError, match="synthetic_disk_failure"):
            collect_universe_cash(
                source.plan(), fetch=source.fetch, web=source.web, checkpoint=state
            )
        assert state.sources == {}


def test_one_parent_cannot_fork_its_remaining_budget(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_api_requests=8)
    parent = tmp_path / "parent"
    with CashCheckpoint(parent, plan, clock=now) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child", plan, clock=now, resume_from=parent, expected_sha256=pin
    ) as state:
        collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert state.api_reserved == 8
    before = len(source.calls)
    with pytest.raises(CheckpointError, match="parent_already_consumed"):
        with CashCheckpoint(
            tmp_path / "fork", plan, clock=now, resume_from=parent, expected_sha256=pin
        ):
            pytest.fail("same source budget must not be forked")
    assert len(source.calls) == before == 8


def test_active_source_is_not_a_resumable_parent(tmp_path: Path) -> None:
    source = ThreeCompanies()
    parent = tmp_path / "parent"
    with CashCheckpoint(parent, source.plan(), clock=now) as state:
        with pytest.raises(CheckpointError, match="source_active"):
            with CashCheckpoint(
                tmp_path / "child",
                source.plan(),
                clock=now,
                resume_from=parent,
                expected_sha256=state.digest,
            ):
                pytest.fail("in-flight source must not fork")


def test_transient_web_failure_stays_pending_and_is_retried(tmp_path: Path) -> None:
    source = ThreeCompanies()
    parent = tmp_path / "parent"
    plan = source.plan()

    def failed(url: str) -> bytes:
        raise ValueError("viewer_transport_error")

    with CashCheckpoint(parent, plan, clock=now) as state:
        first = collect_universe_cash(plan, fetch=source.fetch, web=failed, checkpoint=state)
        assert first.survey.counts["needs_review"] == 0
        assert first.survey.counts["not_processed"] == 3
        assert first.stop_reason == "viewer_transport_error"
        assert state.sources == {}
        pin = state.digest
    # Unattempted companies first; retry the failed company after they are observed.
    for index in range(3):
        child = tmp_path / f"step-{index}"
        with CashCheckpoint(
            child, plan, clock=now, resume_from=parent, expected_sha256=pin
        ) as state:
            result = collect_universe_cash(
                plan, fetch=source.fetch, web=source.web, checkpoint=state
            )
            pin = state.digest
        parent = child
    assert result.survey.counts["document_match"] == 3
    assert result.survey.counts["needs_review"] == 0


def test_rate_limit_response_is_not_frozen_into_the_financial_cache(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), financial_api_business_year=str(source.today.year - 1))
    root = tmp_path / "parent"

    def limited(endpoint: str, params: dict[str, str]) -> bytes:
        if endpoint == "fnlttSinglAcntAll.json":
            return b'{"status":"020","message":"rate limit"}'
        return source.fetch(endpoint, params)

    with CashCheckpoint(root, plan, clock=now) as state:
        partial = collect_universe_cash(plan, fetch=limited, web=source.web, checkpoint=state)
        assert partial.stop_reason == "rate_limit"
        assert partial.survey.counts["not_processed"] == 3
        assert state.audit()["financial_responses_saved"] == 0
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child", plan, clock=now, resume_from=root, expected_sha256=pin
    ) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.survey.counts["document_match"] == 2


def test_remote_claim_rejects_a_parent_before_any_new_dart_requests(tmp_path: Path) -> None:
    source = ThreeCompanies()
    root = tmp_path / "parent"
    with CashCheckpoint(root, source.plan(), clock=now) as state:
        collect_universe_cash(source.plan(), fetch=source.fetch, web=source.web, checkpoint=state)
        pin = state.digest
    before = len(source.calls)

    def refused(value: str) -> None:
        assert value == pin
        raise CheckpointError("remote_parent_already_claimed")

    with pytest.raises(CheckpointError, match="remote_parent_already_claimed"):
        with CashCheckpoint(
            tmp_path / "child",
            source.plan(),
            clock=now,
            resume_from=root,
            expected_sha256=pin,
            remote_claim=refused,
        ):
            pytest.fail("must not start DART after rejected coordinator claim")
    assert len(source.calls) == before
    assert not (root / "consumed.json").exists()


def test_credential_guard_rejects_checkpoint_contents(tmp_path: Path) -> None:
    source = ThreeCompanies()

    def reject(payload: bytes) -> None:
        raise ValueError("credential content")

    with pytest.raises(CheckpointError, match="sensitive_content"):
        with CashCheckpoint(tmp_path / "guarded", source.plan(), clock=now, guard=reject):
            pytest.fail("sensitive checkpoint must not be created")
    assert not (tmp_path / "guarded" / "checkpoint.json").exists()


def test_web_budget_failure_is_not_a_terminal_saved_source(tmp_path: Path) -> None:
    source = ThreeCompanies()
    plan = replace(source.plan(), max_companies=2, max_web_requests=1)
    parent = tmp_path / "parent"
    with CashCheckpoint(parent, plan, clock=now) as state:
        result = collect_universe_cash(plan, fetch=source.fetch, web=source.web, checkpoint=state)
        assert result.survey.counts["needs_review"] == 1
        assert set(state.sources) == {"00000001"}
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child",
        replace(plan, max_web_requests=3),
        clock=now,
        resume_from=parent,
        expected_sha256=pin,
    ) as state:
        result = collect_universe_cash(
            replace(plan, max_web_requests=3), fetch=source.fetch, web=source.web, checkpoint=state
        )
        assert result.survey.counts["document_match"] == 3
        assert state.web_reserved == 3


def test_optional_table_link_failure_keeps_confirmed_cash_and_original_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dartness.cash.workflows.universe as module

    source = ThreeCompanies()
    monkeypatch.setattr(
        module,
        "cash_statement_viewer_url",
        lambda main,
        receipt,
        corp,
        basis,
        *,
        source_statement: f"https://dart.fss.or.kr/report/viewer.do?rcpNo={receipt}",
    )

    def web(url: str) -> bytes:
        if "/report/viewer.do" in url:
            raise ValueError("viewer_transport_error")
        return source.web(url)

    parent = tmp_path / "parent"
    with CashCheckpoint(parent, source.plan(), clock=now) as state:
        result = collect_universe_cash(source.plan(), fetch=source.fetch, web=web, checkpoint=state)
        assert result.survey.counts["document_match"] == 1
        assert state.table_failures["00000001"] == "viewer_transport_error"
        pin = state.digest
    with CashCheckpoint(
        tmp_path / "child", source.plan(), clock=now, resume_from=parent, expected_sha256=pin
    ) as state:
        result = collect_universe_cash(source.plan(), fetch=source.fetch, web=web, checkpoint=state)
        assert result.survey.counts["document_match"] == 2
        assert dict(result.table_failures)["00000001"] == "viewer_transport_error"


@pytest.mark.parametrize(("status", "reason"), [("014", "missing_file"), ("013", "no_data")])
def test_missing_document_is_saved_across_same_day_batches(
    tmp_path: Path, status: str, reason: str
) -> None:
    source = ThreeCompanies()
    plan = source.plan()
    attempts = 0

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        nonlocal attempts
        if endpoint == "document.xml" and params["rcept_no"] == source.receipt(1):
            attempts += 1
            return f"<result><status>{status}</status></result>".encode()
        return source.fetch(endpoint, params)

    previous = None
    pin = None
    for step in range(3):
        root = tmp_path / f"step-{step}"
        with CashCheckpoint(
            root, plan, clock=now, resume_from=previous, expected_sha256=pin
        ) as state:
            result = collect_universe_cash(plan, fetch=fetch, web=source.web, checkpoint=state)
            pin = state.digest
            missing = result.survey.entries[0]
            assert missing.company.corp_code == "00000001"
            assert missing.status == "needs_review"
            assert missing.reason == reason
        previous = root

    assert attempts == 1
    assert state.audit()["sources_pending"] == 0
    assert result.survey.counts["document_match"] == 2
