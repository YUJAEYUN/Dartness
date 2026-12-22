"""Issue one M1 release receipt for the verified workbook and its chat summary."""

import argparse
import hashlib
import json
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path

from dartness.cash.checkpoint import _snapshot
from dartness.cash.stored_json import decode_cash_object
from dartness.cash.workflows.financial_routing import parse_filings
from dartness.cash.workflows.survey import validate_survey_universe
from dartness.companies.exclusions import load_exclusions
from dartness.companies.universe import ListedCompany, UniverseSnapshot
from dartness.disclosures.bundle import (
    collection_array,
    collection_integer,
    collection_object,
    collection_text,
    read_collection_json,
    verified_list,
)
from dartness.disclosures.coverage import (
    ListingCoverage,
    RosterCoverage,
    compare_listings,
    compare_roster,
    merge_market_windows,
)
from dartness.disclosures.history import HistoryResponse, _replay_pages
from dartness.disclosures.listing import ListRequest, ListResult
from dartness.disclosures.responses import CollectionError
from dartness.query.contract import SEOUL, QueryRun, SnapshotRequest
from dartness.subagent_handoff import RecordedSubagents
from scripts import assemble_cash_evaluation as assembly
from scripts.cash_agent_reviews import load_agent_reviews
from scripts.cash_review_queue import cash_review_queue
from scripts.cash_saved_result import read_saved_conditions
from scripts.cash_workbook_verification import read_cash_artifact


@dataclass(frozen=True)
class MarketRun:
    root: Path
    pin: str
    slices: tuple[Path, ...]
    start: date
    day: date
    max_age_months: int
    minimum_krw: int
    previous: Path
    previous_pin: str
    market: tuple[Path, ...]
    closing: Path
    exclusions: Path | None = None
    exclusions_pin: str | None = None
    reviews: tuple[Path, ...] = ()


@dataclass(frozen=True)
class MarketAudit:
    roster: RosterCoverage
    listings: ListingCoverage
    closing_time: datetime
    previous_day: date
    observed_files: tuple[str, ...]
    review: list[dict[str, object]]

    @property
    def recheck_codes(self) -> tuple[str, ...]:
        return tuple(sorted(set(self.roster.recheck_codes) | set(self.listings.recheck_codes)))

    @property
    def complete(self) -> bool:
        return self.roster.complete and self.listings.complete and not self.review

    def to_dict(self) -> dict[str, object]:
        return {
            "status": "diagnostic_only",
            "roster": self.roster.to_dict(),
            "listings": self.listings.to_dict(),
            "recheck_codes": self.recheck_codes,
            "review": self.review,
            "closing_time": self.closing_time.isoformat(),
        }


def _checkpoint(folder: Path, pin: str) -> dict[str, object]:
    raw = read_cash_artifact(folder, "checkpoint/checkpoint.json")
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("market_checkpoint_pin_mismatch")
    record = decode_cash_object(raw)
    if record.get("version") != "cash-checkpoint-v1":
        raise ValueError("market_checkpoint_version")
    roster = _snapshot(record["universe"])
    day = roster.execution_date
    if record.get("execution_date") != day.isoformat() or not (
        assembly._observed(record["created_at"], day)
        <= roster.observed_from
        <= roster.observed_until
        <= assembly._observed(record["updated_at"], day)
    ):
        raise ValueError("market_checkpoint_date_mismatch")
    return record


def _market_window(path: Path, day: date) -> tuple[ListResult, datetime, datetime]:
    record = read_collection_json(path)
    listing = verified_list(path, record)
    start = assembly._observed(record["started_at"], day)
    end = assembly._observed(record["collected_at"], day)
    if start > end or listing.request.corp_code:
        raise ValueError("invalid_market_observation")
    return listing, start, end


def _current(run: MarketRun) -> tuple[UniverseSnapshot, assembly._Run]:
    record = _checkpoint(run.root, run.pin)
    current = _snapshot(record["universe"])
    report = assembly._object_file(run.root, "report.json")
    saved = read_saved_conditions(collection_object(report["survey"]), report["intake"])
    validate_survey_universe(saved.query, current)
    search = collection_object(report["intake"]).get("filing_search")
    if search is not None and search != {
        "from": run.start.isoformat(),
        "through": run.day.isoformat(),
    }:
        raise ValueError("market_filing_dates_mismatch")
    if (
        run.day != current.execution_date
        or run.start > saved.query.earliest_date
        or saved.query.request.mode != "latest"
        or saved.scope != "standalone"
        or run.minimum_krw != saved.minimum
        or run.max_age_months != saved.query.request.max_age_months
    ):
        raise ValueError("market_request_mismatch")
    return current, assembly._Run(
        {},
        saved.minimum,
        saved.query,
        run.start,
        filings=parse_filings(record.get("financial_api_filings", [])),
        require_complete=True,
        m1_evidence=True,
        xbrl_recheck=record.get("xbrl_recheck") is True,
    )


def _prior(run: MarketRun) -> UniverseSnapshot:
    checkpoint = _checkpoint(run.previous, run.previous_pin)
    prior = _snapshot(checkpoint["universe"])
    validate_survey_universe(
        QueryRun(SnapshotRequest("cash", "latest", 0), prior.observed_until), prior
    )
    if prior.execution_date >= run.day:
        raise ValueError("older_market_roster_required")
    raw = assembly._audit_raw(
        run.previous, parse_filings(checkpoint.get("financial_api_filings", []))
    )
    assembly._verify_registry(raw, prior.registry_sha256, prior.execution_date, prior.companies)
    if raw.profiles != dict(prior.profile_sha256):
        raise ValueError("prior_market_profile_mismatch")
    return prior


def _folders(run: MarketRun) -> tuple[Path, ...]:
    return (run.root, *run.slices)


def _inputs(run: MarketRun) -> tuple[str, ...]:
    """Pin the exact manifests (which bind their raw responses), including slice order."""
    files = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (*run.market, run.closing)]
    if (run.exclusions is None) != (run.exclusions_pin is None):
        raise ValueError("market_exclusion_pin_required")
    if run.exclusions is not None:
        files.append(
            hashlib.sha256(read_cash_artifact(run.exclusions, "exclusions.json")).hexdigest()
        )
    for folder in _folders(run):
        names = ("progress.json", "report.json" if folder == run.root else "slice.json")
        files.extend(hashlib.sha256(read_cash_artifact(folder, n)).hexdigest() for n in names)
    if run.reviews:
        files.extend(load_agent_reviews(tuple(run.reviews)).sha256)
    return tuple(files)


def _slice_rows(
    data: dict[str, object], settings: assembly._Run, updated: datetime
) -> Iterator[tuple[object, assembly._Run]]:
    """Replay each processed prefix at its batch time, including a stopped last batch."""
    day = settings.query.execution_date
    observed = assembly._observed(data["started_at"], day)
    companies = collection_array(data["companies"])
    start = cursor = collection_integer(data["start_index"])
    end = collection_integer(data["next_index"])
    if end - start != len(companies) or not settings.query.executed_at <= observed <= updated:
        raise ValueError("market_slice_scope_mismatch")
    for item in collection_array(data["batches"]):
        batch = collection_object(item)
        after = collection_integer(batch["next_index"])
        at = assembly._observed(batch["executed_at"], day)
        selected = collection_array(batch["selected_codes"])
        if (
            collection_integer(batch["start_index"]) != cursor
            or not cursor <= after <= min(end, cursor + len(selected))
            or not observed <= at <= updated
        ):
            raise ValueError("market_batch_scope_mismatch")
        query = QueryRun(settings.query.request, at)
        scope = replace(settings, full_period=True, query=query)
        for index in range(cursor, after):
            row = collection_object(companies[index - start])
            if row["corp_code"] != selected[index - cursor]:
                raise ValueError("market_batch_company_mismatch")
            yield row, scope
        cursor, observed = after, at
    if cursor != end:
        raise ValueError("market_slice_batch_gap")


def _batch(
    run: MarketRun,
    folder: Path,
    current: UniverseSnapshot,
    settings: assembly._Run,
    closing: datetime,
) -> tuple[assembly._Audit, Iterator[tuple[object, assembly._Run]]]:
    raw = assembly._audit_raw(folder, settings.filings)
    if folder == run.root:
        assembly._verify_registry(raw, current.registry_sha256, run.day, current.companies)
        if raw.profiles != dict(current.profile_sha256):
            raise ValueError("market_profile_mismatch")
        data = collection_object(assembly._object_file(folder, "report.json")["survey"])
        checkpoint = _checkpoint(run.root, run.pin)
        raw = replace(raw, pinned_sources=collection_object(checkpoint.get("sources", {})))
        last = max(
            settings.query.executed_at, assembly._observed(checkpoint["updated_at"], run.day)
        )
    else:
        data = assembly._object_file(folder, "slice.json")
        last = assembly._observed(data["updated_at"], run.day)
    if last > closing:
        raise ValueError("market_closing_before_last_batch")
    if folder == run.root:
        return raw, ((item, settings) for item in collection_array(data["companies"]))
    return raw, _slice_rows(data, settings, last)


def _unlinked(row: dict[str, object]) -> bool:
    if row["status"] != "document_match":
        return False
    result = collection_object(row["query_result"])
    report = collection_object(result["selected_report"])
    table = collection_object(report["table_link"])
    highlight = table.get("amount_highlight")
    return not (
        isinstance(highlight, dict)
        and isinstance(highlight.get("url"), str)
        and "#:~:text=" in highlight["url"]
    )


def _diagnose_entry(
    row: dict[str, object], company: ListedCompany, settings: assembly._Run, raw: assembly._Audit
) -> dict[str, object]:
    """Keep failures isolated for diagnosis. Never use this projection for publication."""
    if row["status"] != "needs_review":
        try:
            assembly._checked_row(row.copy(), company, settings, raw)
            if _unlinked(row):
                return dict(row, status="needs_review", reason="missing_amount_highlight")
        except (ValueError, KeyError, TypeError, OSError, CollectionError) as error:
            reason = "source_incomplete"
            if str(error) == "cash_assembly_independent_evidence_required":
                reason = "independent_evidence_missing"
            return dict(row, status="needs_review", reason=reason)
    return row


def _recovered(
    row: dict[str, object],
    company: ListedCompany,
    settings: assembly._Run,
    raw: assembly._Audit,
    record: RecordedSubagents,
) -> dict[str, object] | None:
    """Verify the original hold first; any failed check keeps the company on hold."""
    try:
        assembly._checked_row(row.copy(), company, settings, raw)
        found = assembly.recover_held_row(row, company, settings, raw, record)
    except (ValueError, KeyError, TypeError, OSError, CollectionError):
        return None
    if found is None:
        return None
    entry, _ = found
    if _unlinked(entry):
        return dict(entry, status="needs_review", reason="missing_amount_highlight")
    return entry


def _direct(
    run: MarketRun,
    current: UniverseSnapshot,
    settings: assembly._Run,
    closing: datetime,
    entries: list[dict[str, object]],
    diagnose: bool,
) -> Iterator[ListResult]:
    roster = {company.corp_code: company for company in current.companies}
    seen: set[str] = set()
    records_by_code = load_agent_reviews(tuple(run.reviews)).records if run.reviews else {}
    for folder in _folders(run):
        raw, rows = _batch(run, folder, current, settings, closing)
        for item, batch in rows:
            row = collection_object(item)
            if row["status"] == "not_processed":
                continue
            code = collection_text(row["corp_code"])
            if code not in roster or code in seen:
                raise ValueError("market_duplicate_or_unexpected_company")
            seen.add(code)
            entry = _diagnose_entry(row, roster[code], batch, raw) if diagnose else row
            # Publication replays the original hold again inside the assembly.
            if row["status"] == "needs_review" and code in records_by_code:
                recovered = _recovered(row, roster[code], batch, raw, records_by_code[code])
                entry = recovered or entry
            entries.append(entry)
            records = raw.listings.get(code)
            if records:
                responses = tuple(
                    HistoryResponse(p.parameters, read_cash_artifact(folder, p.file), p.sha256)
                    for p in records
                )
                request = ListRequest(run.start, run.day, code, full_period=batch.full_period)
                yield _replay_pages(request, responses, len(responses))
    entries.extend(
        {"corp_code": code, "status": "not_processed", "reason": "source_bundle_missing"}
        for code in roster.keys() - seen
    )


def _check_missing_profiles(
    run: MarketRun,
    roster: RosterCoverage,
    listings: ListingCoverage,
    after: datetime,
    closing: datetime,
) -> tuple[RosterCoverage, ListingCoverage]:
    """Recheck only codes outside the roster. Never clear a changed receipt at closing."""
    if run.exclusions is None or run.exclusions_pin is None:
        return roster, listings
    if not roster.recheck_codes:
        raise ValueError("unexpected_exclusion_profiles")
    evidence = load_exclusions(
        run.exclusions, roster.recheck_codes, run.day, manifest_sha256=run.exclusions_pin
    )
    if not after <= evidence.observed_from <= evidence.observed_until <= closing:
        raise ValueError("invalid_exclusion_observation")
    checked = set(evidence.verified_exclusions)
    updated = replace(
        roster,
        verified_exclusions=tuple(sorted(checked.union(roster.verified_exclusions))),
        recheck_codes=evidence.recheck_codes,
    )
    if listings.day_changes:
        return updated, listings
    return updated, replace(
        listings, recheck_codes=tuple(sorted(set(listings.recheck_codes) - checked))
    )


def audit_market(run: MarketRun, *, diagnose: bool = True) -> MarketAudit:
    """Diagnose source coverage without claiming financial correctness or emitting a workbook."""
    inputs = _inputs(run)
    current, settings = _current(run)
    prior = _prior(run)
    windows = [_market_window(path, run.day) for path in run.market]
    market = merge_market_windows((item[0] for item in windows), start=run.start, end=run.day)
    close, started, ended = _market_window(run.closing, run.day)
    if any(stop > started for _, _, stop in windows) or run.closing.resolve() in {
        p.resolve() for p in run.market
    }:
        raise ValueError("last_day_must_be_reobserved")
    entries: list[dict[str, object]] = []
    roster = compare_roster(current, (c.corp_code for c in prior.companies), market)
    listings = compare_listings(
        current,
        market,
        _direct(run, current, settings, started, entries, diagnose),
        final_day=close,
    )
    roster, listings = _check_missing_profiles(
        run,
        roster,
        listings,
        max(current.observed_until, *(stop for _, _, stop in windows)),
        started,
    )
    return MarketAudit(
        roster, listings, ended, prior.execution_date, inputs, cash_review_queue(entries)
    )


def _now() -> datetime:
    return datetime.now(SEOUL)


def _issue_time(run: MarketRun, earliest: datetime) -> datetime:
    now = _now()
    if now.utcoffset() is None or now < earliest or now.astimezone(SEOUL).date() != run.day:
        raise ValueError("invalid_market_issue_time")
    return now


def release(run: MarketRun, output: Path) -> dict[str, object]:
    """Only publish the staging directory after both independent checks have passed."""
    if output.exists() or output.is_symlink():
        raise ValueError("market_release_new_output_required")
    audit = audit_market(run, diagnose=False)
    started = _issue_time(run, audit.closing_time)
    if not audit.complete:
        raise ValueError("market_coverage_incomplete")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "verified"
        result = assembly.assemble_cash_evaluation(
            run.root,
            run.pin,
            run.start,
            run.slices,
            stage,
            require_complete=True,
            m1_evidence=True,
            review_folders=tuple(run.reviews),
        )
        checks = collection_object(result["assembly"])
        if (
            checks.get("additional_evidence_verified") is not True
            or checks.get("decision_coverage") != "complete_within_roster"
        ):
            raise ValueError("market_decisions_incomplete")
        survey = collection_object(result["survey"])
        if any(_unlinked(collection_object(row)) for row in collection_array(survey["companies"])):
            raise ValueError("verified_cash_highlight_required")
        counts = collection_object(survey["counts"])
        if _inputs(run) != audit.observed_files:
            raise ValueError("market_inputs_changed")
        receipt: dict[str, object] = {
            "history_start": run.start.isoformat(),
            "previous_day": audit.previous_day.isoformat(),
            "market_and_batch_sha256": list(audit.observed_files),
            "status": "verified_market_cash",
            "execution_date": run.day.isoformat(),
            "roster_sha256": run.pin,
            "previous_roster_sha256": run.previous_pin,
            "minimum_krw": run.minimum_krw,
            "max_age_months": run.max_age_months,
            "scope": "standalone",
            "target_count": checks["universe_count"],
            "match_count": counts["document_match"],
            "workbook_sha256": hashlib.sha256((stage / "matches.xlsx").read_bytes()).hexdigest(),
            "report_sha256": hashlib.sha256((stage / "report.json").read_bytes()).hexdigest(),
            "closing_time": audit.closing_time.isoformat(),
        }
        receipt["issued_at"] = _issue_time(run, started).isoformat()
        (stage / "release.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        stage.rename(output)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pin", required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--previous-pin", required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    parser.add_argument("--max-age-months", type=int, required=True)
    parser.add_argument("--minimum-krw", type=int, required=True)
    parser.add_argument("--market", type=Path, action="append", required=True)
    parser.add_argument("--closing", type=Path, required=True)
    parser.add_argument("--slice", dest="slices", type=Path, action="append", default=[])
    parser.add_argument("--reviews", type=Path, action="append", default=[])
    parser.add_argument("--exclusions", type=Path)
    parser.add_argument("--exclusions-pin")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--audit-only", action="store_true")
    args = vars(parser.parse_args())
    diagnostic = args.pop("audit_only")
    output = args.pop("output")
    run = MarketRun(**args)
    try:
        if diagnostic:
            audit = audit_market(run)
            print(json.dumps(audit.to_dict(), ensure_ascii=False))
            if not audit.complete:
                raise SystemExit(2)
            return
        result = release(run, output)
    except (ValueError, KeyError, TypeError, CollectionError, OSError) as error:
        raise SystemExit("M1 전수 결과 발행 중단. 원본과 조회 조건을 확인하세요.") from error
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
