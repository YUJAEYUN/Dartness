"""Same-run raw evidence checkpoint. Digests bind contents, not source truth or identity."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Self, cast

from dartness.cash.contract import CashBasis, bases_for_scope
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.stored_json import CheckpointError as CheckpointError
from dartness.cash.stored_json import cash_object as _obj
from dartness.cash.stored_json import decode_cash_object as _decode
from dartness.cash.workflows.crosscheck import XbrlSource, expected_xbrl
from dartness.cash.workflows.financial_routing import filing_settings
from dartness.cash.workflows.latest import (
    BodyObservation,
    CorrectionLookup,
    CorrectionPair,
    latest_period_rows,
    periodic_candidates,
    quarterly_correction_lookup,
    query_latest_cash,
)
from dartness.cash.workflows.survey import (
    CashSourceFailure,
    CashSurveySources,
    validate_survey_universe,
)
from dartness.companies.universe import ListedCompany, UniverseSnapshot
from dartness.disclosures.history import (
    MAX_HISTORY_BYTES,
    FilingHistory,
    HistoryResponse,
    validate_history_budget,
)
from dartness.disclosures.listing import ListRequest
from dartness.query.contract import SEOUL, QueryRun

if TYPE_CHECKING:
    from dartness.cash.workflows.universe import UniverseCashPlan

_LIMIT = 32 * 1024 * 1024
_TOTAL = 512 * 1024 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")


def _default(value: object) -> str:
    if isinstance(value, date | Decimal):
        return str(value)
    raise TypeError("checkpoint_supported_scalar_required")


def _encode(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_default,
        allow_nan=False,
    ).encode()


def _list(value: object) -> list[object]:
    if not isinstance(value, list):
        raise CheckpointError("checkpoint_array_required")
    return list(value)


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise CheckpointError("checkpoint_text_required")
    return value


def _integer(value: object) -> int:
    if type(value) is not int or value < 0:
        raise CheckpointError("checkpoint_nonnegative_integer_required")
    return value


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise CheckpointError("checkpoint_regular_file_required")
    with path.open("rb") as handle:
        payload = handle.read(_LIMIT + 1)
    if len(payload) > _LIMIT:
        raise CheckpointError("checkpoint_file_too_large")
    return payload


def code_fingerprint() -> str:
    root = Path(__file__).parent.parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(_read(path))
    return digest.hexdigest()


def plan_fingerprint(plan: UniverseCashPlan) -> str:
    fields = asdict(plan)
    if not plan.financial_api_filings:
        del fields["financial_api_filings"]
    for field in ("max_api_requests", "max_web_requests", "max_companies", "profile_workers"):
        del fields[field]
    # Ordering of per-company declarations does not change their meaning.
    fields["basis_by_corp"] = sorted(plan.basis_by_corp)
    fields["target_codes"] = sorted(plan.target_codes)
    return hashlib.sha256(_encode(fields)).hexdigest()


def financial_request_key(endpoint: str, params: dict[str, str]) -> str:
    return hashlib.sha256(_encode({"endpoint": endpoint, "params": params})).hexdigest()


def _recheck_settings(plan: UniverseCashPlan) -> dict[str, bool]:
    return {"xbrl_recheck": True} if plan.recheck_xbrl else {}


def _require_checkpoint_plan(data: dict[str, object], plan: UniverseCashPlan) -> None:
    filings = {key: data[key] for key in ("financial_api_filings",) if key in data}
    if (
        data.get("version") != "cash-checkpoint-v1"
        or data.get("plan_sha256") != plan_fingerprint(plan)
        or data.get("xbrl_recheck", False) is not plan.recheck_xbrl
        or filings != filing_settings(plan.financial_api_filings)
        or data.get("code_sha256") != code_fingerprint()
    ):
        raise CheckpointError("checkpoint_condition_or_code_changed")


def _snapshot(value: object) -> UniverseSnapshot:
    data = _obj(value)
    companies = []
    for raw in _list(data["companies"]):
        c = _obj(raw)
        companies.append(
            ListedCompany(
                _text(c["corp_code"]),
                _text(c["name"]),
                _text(c["market"]),
                _text(c["stock_code"]),
                tuple(_text(v) for v in _list(c["registry_stock_codes"])),
                tuple(date.fromisoformat(_text(v)) for v in _list(c["registry_modified_dates"])),
            )
        )
    profiles = []
    for raw in _list(data["profile_sha256"]):
        pair = _list(raw)
        if len(pair) != 2:
            raise CheckpointError("checkpoint_profile_pair_required")
        profiles.append((_text(pair[0]), _text(pair[1])))
    return UniverseSnapshot(
        date.fromisoformat(_text(data["execution_date"])),
        datetime.fromisoformat(_text(data["observed_from"])),
        datetime.fromisoformat(_text(data["observed_until"])),
        _text(data["registry_sha256"]),
        tuple(profiles),
        tuple(companies),
        tuple(_text(v) for v in _list(data["excluded_other_corps"])),
        _integer(data["requests"]),
        _text(data["registry_source"]),
        _text(data["profile_source"]),
    )


def load_pinned_cash_roster(
    path: Path, pin: str, original_plan: UniverseCashPlan, now: datetime
) -> UniverseSnapshot:
    """Read the complete roster from an exact initial checkpoint receipt."""
    if path.name != "checkpoint.json" or any(parent.is_symlink() for parent in path.parents):
        raise CheckpointError("checkpoint_regular_path_required")
    if not isinstance(pin, str) or _DIGEST.fullmatch(pin) is None:
        raise CheckpointError("checkpoint_external_digest_required")
    if original_plan.target_codes:
        raise CheckpointError("checkpoint_full_roster_plan_required")
    payload = _read(path)
    if hashlib.sha256(payload).hexdigest() != pin:
        raise CheckpointError("checkpoint_external_hash_mismatch")
    try:
        data = _decode(payload)
        _require_checkpoint_plan(data, original_plan)
        run = QueryRun(original_plan.request, now)
        if _text(data["execution_date"]) != run.execution_date.isoformat():
            raise CheckpointError("checkpoint_same_execution_day_required")
        if data["universe"] is None:
            raise CheckpointError("checkpoint_universe_required")
        universe = _snapshot(data["universe"])
        validate_survey_universe(run, universe)
        created = datetime.fromisoformat(_text(data["created_at"]))
        updated = datetime.fromisoformat(_text(data["updated_at"]))
        if (
            any(
                t.utcoffset() is None or t.astimezone(SEOUL).date() != run.execution_date
                for t in (created, updated)
            )
            or not created <= universe.observed_from <= universe.observed_until <= updated <= now
        ):
            raise CheckpointError("checkpoint_observation_order")
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise CheckpointError("checkpoint_roster_invalid") from error
    return universe


def _checkpoint_correction_lookup(
    original: str,
    correction: str,
    reports: Sequence[StoredCashReport],
    bodies: Sequence[BodyObservation],
) -> CorrectionLookup:
    disclosures = {r.disclosure.receipt: r.disclosure for r in reports}
    observations = {b.receipt: b for b in bodies}
    if len(disclosures) != len(reports) or len(observations) != len(bodies):
        raise CheckpointError("checkpoint_correction_duplicate_receipt")
    try:
        return quarterly_correction_lookup(
            disclosures[original],
            disclosures[correction],
            observations[original],
            observations[correction],
        )
    except (KeyError, ValueError) as error:
        raise CheckpointError("checkpoint_correction_relation_invalid") from error


def _checkpoint_pair(
    lookup: CorrectionLookup, payload: bytes, observed_at: datetime, saved_by: datetime
) -> CorrectionPair:
    if observed_at.utcoffset() is None or observed_at > saved_by:
        raise CheckpointError("checkpoint_correction_observation_order")
    try:
        return lookup.with_errata(payload, observed_at)
    except ValueError as error:
        raise CheckpointError("checkpoint_correction_observation_invalid") from error


class CashCheckpoint:
    """One writer per filesystem root; no distributed fencing or authenticity claim."""

    def __init__(
        self,
        root: Path,
        plan: UniverseCashPlan,
        *,
        clock: Callable[[], datetime],
        resume_from: Path | None = None,
        expected_sha256: str | None = None,
        guard: Callable[[bytes], None] | None = None,
        remote_claim: Callable[[str], None] | None = None,
    ) -> None:
        self.root, self.plan, self.clock = root, plan, clock
        self.guard = guard
        self.remote_claim = remote_claim
        self._claim_path: Path | None = None
        self._remote_claimed = False
        self._source_fd: int | None = None
        self.digest = ""
        self._fd: int | None = None
        self._state: dict[str, object] = {}
        self.universe: UniverseSnapshot | None = None
        self.sources: dict[str, CashSurveySources | CashSourceFailure] = {}
        self._financial: dict[str, object] = {}
        self._stored_bytes = 0
        self._initial_api = self._initial_web = 0
        self._resume_from, self._expected = resume_from, expected_sha256

    def __enter__(self) -> Self:
        # Imported only when the explicitly selected Linux checkpoint is used.
        import fcntl

        now = self.clock()
        QueryRun(self.plan.request, now)
        if self.root.exists() or self.root.is_symlink():
            raise CheckpointError("unused_checkpoint_destination_required")
        if (self._resume_from is None) != (self._expected is None):
            raise CheckpointError("checkpoint_source_and_external_digest_required")
        self.root.mkdir(parents=True)
        try:
            self._fd = os.open(self.root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            (self.root / "blobs").mkdir()
            if self._resume_from is None:
                self._state = {
                    "version": "cash-checkpoint-v1",
                    "plan_sha256": plan_fingerprint(self.plan),
                    **filing_settings(self.plan.financial_api_filings),
                    **_recheck_settings(self.plan),
                    "code_sha256": code_fingerprint(),
                    "execution_date": now.astimezone(SEOUL).date().isoformat(),
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                    "api_reserved": 0,
                    "web_reserved": 0,
                    "universe": None,
                    "sources": {},
                    "table_failures": {},
                    "attempts": {},
                    "financial": {},
                    "last_provider_stop": None,
                }
            else:
                try:
                    self._lock_source(self._resume_from)
                    self._restore(self._resume_from, cast(str, self._expected), now)
                    self._claim_source(self._resume_from, cast(str, self._expected))
                    if self.remote_claim is not None:
                        self.remote_claim(cast(str, self._expected))
                        self._remote_claimed = True
                except (KeyError, TypeError, ValueError) as error:
                    raise CheckpointError("checkpoint_schema_invalid") from error
            self._initial_api, self._initial_web = self.api_reserved, self.web_reserved
            self._commit()
            if self._source_fd is not None:
                os.close(self._source_fd)
                self._source_fd = None
            return self
        except BaseException:
            try:
                if not self._remote_claimed:
                    (self.root / "checkpoint.json").unlink(missing_ok=True)
                    if self._claim_path is not None:
                        self._claim_path.unlink(missing_ok=True)
            finally:
                self.close()
            raise

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._source_fd is not None:
            os.close(self._source_fd)
            self._source_fd = None
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def _lock_source(self, source: Path) -> None:
        import fcntl

        if source.is_symlink() or (source / ".lock").is_symlink():
            raise CheckpointError("checkpoint_symlink_root")
        self._source_fd = os.open(source / ".lock", os.O_RDWR | os.O_NOFOLLOW)
        try:
            fcntl.flock(self._source_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise CheckpointError("checkpoint_source_active") from error
        if (source / "consumed.json").exists() or (source / "consumed.json").is_symlink():
            raise CheckpointError("checkpoint_parent_already_consumed")

    def _claim_source(self, source: Path, pin: str) -> None:
        path = source / "consumed.json"
        payload = _encode({"parent_sha256": pin, "destination": str(self.root.resolve())})
        if self.guard:
            self.guard(payload)
        with path.open("xb") as handle:
            self._claim_path = path
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())

    @property
    def api_reserved(self) -> int:
        return _integer(self._state["api_reserved"])

    @property
    def web_reserved(self) -> int:
        return _integer(self._state["web_reserved"])

    def validate(self, plan: UniverseCashPlan, now: datetime) -> None:
        if (
            self._fd is None
            or plan_fingerprint(plan) != self._state["plan_sha256"]
            or self._state.get("xbrl_recheck", False) is not plan.recheck_xbrl
        ):
            raise CheckpointError("checkpoint_open_plan_required")
        if QueryRun(plan.request, now).execution_date.isoformat() != self._state["execution_date"]:
            raise CheckpointError("checkpoint_same_execution_day_required")
        prior = datetime.fromisoformat(_text(self._state["updated_at"]))
        if prior.utcoffset() is None or now < prior:
            raise CheckpointError("checkpoint_clock_reversed")

    def _commit(self) -> None:
        now = self.clock()
        self.validate(self.plan, now)
        self._state["updated_at"] = now.isoformat()
        payload = _encode(self._state)
        if len(payload) > _LIMIT:
            raise CheckpointError("checkpoint_metadata_too_large")
        if self.guard:
            try:
                self.guard(payload)
            except ValueError as error:
                raise CheckpointError("checkpoint_sensitive_content_rejected") from error
        with tempfile.NamedTemporaryFile(dir=self.root, prefix=".pending-", delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
                os.replace(temp, self.root / "checkpoint.json")
            finally:
                temp.unlink(missing_ok=True)
        directory = os.open(self.root, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self.digest = hashlib.sha256(payload).hexdigest()
        print(f"cash-checkpoint-sha256={self.digest}", flush=True)

    def _blob(self, payload: bytes) -> str:
        if len(payload) > _LIMIT:
            raise CheckpointError("checkpoint_blob_too_large")
        if self.guard:
            try:
                self.guard(payload)
            except ValueError as error:
                raise CheckpointError("checkpoint_sensitive_content_rejected") from error
        digest = hashlib.sha256(payload).hexdigest()
        target = self.root / "blobs" / digest
        if target.exists() or target.is_symlink():
            if _read(target) != payload:
                raise CheckpointError("checkpoint_blob_mismatch")
            return digest
        if self._stored_bytes + len(payload) > _TOTAL:
            raise CheckpointError("checkpoint_storage_budget")
        with target.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        self._stored_bytes += len(payload)
        return digest

    def _get_blob(self, digest: object, base: Path | None = None) -> bytes:
        name = _text(digest)
        if _DIGEST.fullmatch(name) is None:
            raise CheckpointError("checkpoint_blob_digest_required")
        root = base if base is not None else self.root
        if root.is_symlink() or (root / "blobs").is_symlink():
            raise CheckpointError("checkpoint_symlink_root")
        payload = _read(root / "blobs" / name)
        if hashlib.sha256(payload).hexdigest() != name:
            raise CheckpointError("checkpoint_blob_hash_mismatch")
        if base is not None:
            self._blob(payload)
        return payload

    def reserve(self, kind: str) -> None:
        if kind not in ("api", "web"):
            raise CheckpointError("checkpoint_request_kind_required")
        self.validate(self.plan, self.clock())
        field, limit = (
            ("api_reserved", self.plan.max_api_requests)
            if kind == "api"
            else ("web_reserved", self.plan.max_web_requests)
        )
        old = _integer(self._state[field])
        if limit is not None and old >= limit:
            raise CheckpointError("checkpoint_request_budget")
        self._state[field] = old + 1
        self._commit()

    def record_stop(self, reason: str) -> None:
        self._state["last_provider_stop"] = {
            "reason": reason,
            "observed_at": self.clock().isoformat(),
        }
        self._commit()

    @property
    def attempts(self) -> dict[str, int]:
        return {k: _integer(v) for k, v in _obj(self._state["attempts"]).items()}

    def begin_company(self, code: str) -> None:
        values = self.attempts
        values[code] = values.get(code, 0) + 1
        self._state["attempts"] = values
        self._commit()

    def save_universe(self, universe: UniverseSnapshot) -> None:
        validate_survey_universe(QueryRun(self.plan.request, self.clock()), universe)
        self.universe = universe
        self._state["universe"] = asdict(universe)
        self._commit()

    def _save_correction(self, source: CashSurveySources) -> dict[str, object] | None:
        if not source.pairs:
            return None
        if len(source.pairs) != 1:
            raise CheckpointError("checkpoint_single_same_day_correction_required")
        pair = source.pairs[0]
        lookup = _checkpoint_correction_lookup(
            pair.original_receipt, pair.correction_receipt, source.reports, source.bodies
        )
        if (
            _checkpoint_pair(lookup, pair.web.errata_html, pair.web.observed_at, self.clock())
            != pair
        ):
            raise CheckpointError("checkpoint_correction_body_or_url_mismatch")
        return {
            "original_receipt": pair.original_receipt,
            "correction_receipt": pair.correction_receipt,
            "errata_blob": self._blob(pair.web.errata_html),
            "errata_url": pair.web.errata_url,
            "observed_at": pair.web.observed_at.isoformat(),
        }

    def _save_source(self, source: CashSurveySources) -> dict[str, object]:
        history = source.history
        if not isinstance(history, FilingHistory):
            raise CheckpointError("checkpoint_requires_company_history")
        return {
            "basis": source.basis,
            "max_requests": history.max_requests,
            "latest_period_only": source.latest_period_only,
            "request": asdict(history.request),
            "started_at": history.started_at.isoformat(),
            "collected_at": history.collected_at.isoformat(),
            "responses": [
                {
                    "parameters": dict(r.parameters),
                    "blob": self._blob(r.payload),
                    "sha256": r.sha256,
                }
                for r in history.responses
            ],
            "reports": [
                {"receipt": r.disclosure.receipt, "blob": self._blob(r.archive)}
                for r in source.reports
            ],
            "bodies": [
                {
                    "receipt": b.receipt,
                    "blob": self._blob(b.payload),
                    "observed_at": b.observed_at.isoformat(),
                }
                for b in source.bodies
            ],
            **(
                {
                    "xbrl": {
                        "receipt": source.xbrl.receipt,
                        "report_code": source.xbrl.report_code,
                        "blob": self._blob(source.xbrl.payload),
                    }
                }
                if source.xbrl
                else {}
            ),
            "same_day_correction": self._save_correction(source),
            "table": self._blob(source.table_section) if source.table_section is not None else None,
        }

    def save_source(
        self,
        code: str,
        source: CashSurveySources | CashSourceFailure,
        table_failure: str | None = None,
    ) -> None:
        if self.universe is None or code not in {c.corp_code for c in self.universe.companies}:
            raise CheckpointError("checkpoint_company_outside_universe")
        record = (
            {"failure": source.reason}
            if isinstance(source, CashSourceFailure)
            else self._save_source(source)
        )
        records = _obj(self._state["sources"])
        if code in records:
            raise CheckpointError("checkpoint_source_already_saved")
        records[code] = record
        self._state["sources"] = records
        if table_failure is not None:
            failures = _obj(self._state["table_failures"])
            failures[code] = table_failure
            self._state["table_failures"] = failures
        self.sources[code] = source
        self._commit()

    @property
    def table_failures(self) -> dict[str, str]:
        return {k: _text(v) for k, v in _obj(self._state["table_failures"]).items()}

    def _load_source(
        self, value: object, now: datetime, base: Path, *, saved_by: datetime | None = None
    ) -> CashSurveySources | CashSourceFailure:
        data = _obj(value)
        if set(data) == {"failure"}:
            return CashSourceFailure(_text(data["failure"]))
        request = _obj(data["request"])
        req = ListRequest(
            date.fromisoformat(_text(request["start"])),
            date.fromisoformat(_text(request["end"])),
            _text(request["corp_code"]),
            _text(request["corp_cls"]),
            _text(request["disclosure_type"]),
        )
        max_requests = validate_history_budget(data.get("max_requests", 10))
        records = _list(data["responses"])
        if max_requests is not None and len(records) > max_requests:
            raise CheckpointError("history_responses_exceed_budget")
        responses = []
        total_bytes = 0
        for raw in records:
            row = _obj(raw)
            params = _obj(row["parameters"])
            payload = self._get_blob(row["blob"], base)
            total_bytes += len(payload)
            if (max_requests is None or max_requests > 10) and total_bytes > MAX_HISTORY_BYTES:
                raise CheckpointError("history_responses_too_large")
            responses.append(
                HistoryResponse(
                    tuple((k, _text(v)) for k, v in params.items()),
                    payload,
                    _text(row["sha256"]),
                )
            )
        if req.start != self.plan.history_start:
            raise CheckpointError("checkpoint_history_window_changed")
        history = FilingHistory(
            req,
            tuple(responses),
            datetime.fromisoformat(_text(data["started_at"])),
            datetime.fromisoformat(_text(data["collected_at"])),
            max_requests=max_requests,
        )
        rows = {row.receipt: row for row in history.replay(now).items}
        reports = []
        for raw in _list(data["reports"]):
            row = _obj(raw)
            receipt = _text(row["receipt"])
            if receipt not in rows:
                raise CheckpointError("checkpoint_report_outside_history")
            reports.append(StoredCashReport(rows[receipt], self._get_blob(row["blob"], base)))
        bodies = []
        for raw in _list(data["bodies"]):
            row = _obj(raw)
            bodies.append(
                BodyObservation(
                    _text(row["receipt"]),
                    self._get_blob(row["blob"], base),
                    datetime.fromisoformat(_text(row["observed_at"])),
                )
            )
        latest_period_only = data.get("latest_period_only", False)
        if type(latest_period_only) is not bool or (
            latest_period_only and self.plan.request.mode != "latest"
        ):
            raise CheckpointError("checkpoint_latest_period_scope_invalid")
        listed = tuple(rows.values())
        scoped_rows = (
            latest_period_rows(listed, basis=self.plan.scope)
            if latest_period_only
            else periodic_candidates(listed)
        )
        expected = {row.receipt for row in scoped_rows}
        if (
            not expected
            or len(expected) > self.plan.max_reports_per_company
            or len(reports) != len(expected)
            or {r.disclosure.receipt for r in reports} != expected
            or len(bodies) != len(expected)
            or {b.receipt for b in bodies} != expected
        ):
            raise CheckpointError("checkpoint_source_coverage_mismatch")
        for body in bodies:
            if (
                body.observed_at.utcoffset() is None
                or not history.collected_at <= body.observed_at <= now
            ):
                raise CheckpointError("checkpoint_body_observation_order")
        basis = _text(data["basis"])
        allowed = bases_for_scope(self.plan.scope)
        if basis not in allowed:
            raise CheckpointError("checkpoint_basis_required")
        pairs: tuple[CorrectionPair, ...] = ()
        if (raw_correction := data.get("same_day_correction")) is not None:
            pair = _obj(raw_correction)
            if set(pair) != {
                "original_receipt",
                "correction_receipt",
                "errata_blob",
                "errata_url",
                "observed_at",
            }:
                raise CheckpointError("checkpoint_correction_fields_required")
            lookup = _checkpoint_correction_lookup(
                _text(pair["original_receipt"]), _text(pair["correction_receipt"]), reports, bodies
            )
            if lookup.errata_url != _text(pair["errata_url"]):
                raise CheckpointError("checkpoint_correction_body_or_url_mismatch")
            pairs = (
                _checkpoint_pair(
                    lookup,
                    self._get_blob(pair["errata_blob"], base),
                    datetime.fromisoformat(_text(pair["observed_at"])),
                    saved_by or now,
                ),
            )
        restored = CashSurveySources(
            cast(CashBasis, basis),
            history,
            tuple(reports),
            tuple(bodies),
            pairs=pairs,
            table_section=self._get_blob(data["table"], base)
            if data["table"] is not None
            else None,
            latest_period_only=latest_period_only,
        )

        return self._restore_xbrl(restored, data, base, now)

    def _restore_xbrl(
        self, source: CashSurveySources, data: dict[str, object], base: Path, now: datetime
    ) -> CashSurveySources:
        required = None
        if self.plan.recheck_xbrl:
            # The stored mode is a claim. Recreate the initial choice before accepting
            # a fallback to comparative columns of later filings.
            rows = latest_period_rows(source.history.replay(now).items, basis=source.basis)
            receipts = {row.receipt for row in rows}
            selected = query_latest_cash(
                QueryRun(self.plan.request, now),
                source.reports[0].disclosure.corp_code,
                source.basis,
                self.plan.minimum_krw,
                source.history,
                tuple(r for r in source.reports if r.disclosure.receipt in receipts),
                tuple(b for b in source.bodies if b.receipt in receipts),
                source.pairs,
                latest_period_only=True,
            )
            fallback = selected.reason == "latest_period_current_column_required"
            if source.latest_period_only == fallback:
                raise CheckpointError("checkpoint_latest_period_scope_invalid")
            required = expected_xbrl(selected)
        if required is None and "xbrl" not in data:
            return source
        row = _obj(data.get("xbrl"))
        if set(row) != {"receipt", "report_code", "blob"} or required != (
            row["receipt"],
            row["report_code"],
        ):
            raise CheckpointError("checkpoint_xbrl_source_mismatch")
        return replace(
            source,
            xbrl=XbrlSource(
                _text(row["receipt"]), _text(row["report_code"]), self._get_blob(row["blob"], base)
            ),
        )

    def _restore(self, source: Path, expected: str, now: datetime) -> None:
        if source.is_symlink() or _DIGEST.fullmatch(expected) is None:
            raise CheckpointError("checkpoint_external_digest_required")
        payload = _read(source / "checkpoint.json")
        if hashlib.sha256(payload).hexdigest() != expected:
            raise CheckpointError("checkpoint_external_hash_mismatch")
        data = _decode(payload)
        _require_checkpoint_plan(data, self.plan)
        expected_fields = {
            "version",
            "plan_sha256",
            "code_sha256",
            "execution_date",
            "created_at",
            "updated_at",
            "api_reserved",
            "web_reserved",
            "universe",
            "sources",
            "table_failures",
            "attempts",
            "financial",
            "last_provider_stop",
            *filing_settings(self.plan.financial_api_filings),
            *_recheck_settings(self.plan),
        }
        if set(data) != expected_fields:
            raise CheckpointError("checkpoint_version_fields_required")
        self._state = data
        self.validate(self.plan, now)
        updated = datetime.fromisoformat(_text(data["updated_at"]))
        created = datetime.fromisoformat(_text(data["created_at"]))
        if (
            updated.utcoffset() is None
            or created.utcoffset() is None
            or not created <= updated <= now
        ):
            raise CheckpointError("checkpoint_observation_order")
        stop = data["last_provider_stop"]
        if stop is not None:
            stop_record = _obj(stop)
            if set(stop_record) != {"reason", "observed_at"}:
                raise CheckpointError("checkpoint_stop_fields_required")
            _text(stop_record["reason"])
            observed = datetime.fromisoformat(_text(stop_record["observed_at"]))
            if observed.utcoffset() is None or not created <= observed <= updated:
                raise CheckpointError("checkpoint_stop_time_invalid")
        if (
            self.plan.max_api_requests is not None
            and self.api_reserved > self.plan.max_api_requests
        ) or (
            self.plan.max_web_requests is not None
            and self.web_reserved > self.plan.max_web_requests
        ):
            raise CheckpointError("checkpoint_budget_below_consumption")
        if data["universe"] is not None:
            self.universe = _snapshot(data["universe"])
            validate_survey_universe(QueryRun(self.plan.request, now), self.universe)
        records = _obj(data["sources"])
        _ = self.attempts
        if records and self.universe is None:
            raise CheckpointError("checkpoint_universe_required")
        codes = {c.corp_code for c in self.universe.companies} if self.universe else set()
        if set(self.attempts) - codes:
            raise CheckpointError("checkpoint_unexpected_company_attempt")
        if set(records) - codes or (
            self.plan.target_codes and set(records) - set(self.plan.target_codes)
        ):
            raise CheckpointError("checkpoint_unexpected_company")
        try:
            for code, record in records.items():
                item = self._load_source(record, now, source, saved_by=updated)
                if isinstance(item, CashSurveySources) and item.history.request.corp_code != code:
                    raise CheckpointError("checkpoint_history_company_mismatch")
                self.sources[code] = item
            self._financial = _obj(data["financial"])
            for record in self._financial.values():
                api_record = _obj(record)
                stamp = datetime.fromisoformat(_text(api_record["observed_at"]))
                if stamp.utcoffset() is None or not created <= stamp <= now:
                    raise CheckpointError("checkpoint_api_observation_order")
                self._get_blob(api_record["blob"], source)
        except (KeyError, TypeError) as error:
            raise CheckpointError("checkpoint_source_schema_invalid") from error

    def cached_financial(self, endpoint: str, params: dict[str, str]) -> bytes | None:
        if endpoint != "fnlttSinglAcntAll.json":
            return None
        key = financial_request_key(endpoint, params)
        record = self._financial.get(key)
        return self._get_blob(_obj(record)["blob"]) if record is not None else None

    def save_financial(self, endpoint: str, params: dict[str, str], payload: bytes) -> None:
        if endpoint != "fnlttSinglAcntAll.json":
            return
        try:
            response = _decode(payload)
        except CheckpointError:
            return
        if response.get("status") not in ("000", "013"):
            return
        key = financial_request_key(endpoint, params)
        self._financial[key] = {
            "blob": self._blob(payload),
            "observed_at": self.clock().isoformat(),
        }
        self._state["financial"] = self._financial
        self._commit()

    def audit(self) -> dict[str, object]:
        return {
            "version": "cash-checkpoint-v1",
            "last_provider_stop": self._state["last_provider_stop"],
            "sha256": self.digest,
            "execution_date": self._state["execution_date"],
            "sources_saved": len(self.sources),
            "company_attempts": self.attempts,
            "sources_pending": (len(self.universe.companies) - len(self.sources))
            if self.universe
            else None,
            "api_reserved_total": self.api_reserved,
            "web_reserved_total": self.web_reserved,
            "api_reserved_this_attempt": self.api_reserved - self._initial_api,
            "web_reserved_this_attempt": self.web_reserved - self._initial_web,
            "financial_responses_saved": len(self._financial),
            "source_truth_authenticated": False,
            "resume_source_observations_refreshed": False,
        }
