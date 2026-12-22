"""Verify completed cash batches against one pinned roster and assemble their results offline."""

import argparse
import hashlib
import json
import re
import tempfile
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.worksheet import Worksheet

from dartness.cash.checkpoint import _snapshot, financial_request_key
from dartness.cash.contract import (
    FINANCIAL_API_ENDPOINT,
    CashBasis,
    CashEvidence,
    CashQuery,
    CashValue,
    IssuerKrwTranslation,
    bases_for_scope,
)
from dartness.cash.corrections.binding import CorrectionWebInputs
from dartness.cash.evidence import STATEMENT_CONFLICT
from dartness.cash.extraction.candidates import StoredCashReport
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.result import DOCUMENT_VIEWER_CONFLICT, CashReportResult
from dartness.cash.stored_json import CheckpointError, decode_cash_object
from dartness.cash.verification.cell_review import CellTask
from dartness.cash.verification.statements import CLOSING_AMOUNT_UNVERIFIED, compare_statements
from dartness.cash.verification.viewer import (
    ViewerAmountConflict,
    cash_statement_viewer_url,
    verify_cash_viewer,
)
from dartness.cash.verification.viewer_result import attach_verified_viewer
from dartness.cash.workbook import (
    CASH_NUMBER_FORMAT,
    _new_cash_sheet,
    _numeric_eok,
    _save_cash_sheet,
    _text,
    add_cash_review_sheet,
    cash_match_note,
    cash_survey_summary,
    format_cash_minimum,
)
from dartness.cash.workflows.crosscheck import XbrlSource, apply_xbrl, expected_xbrl
from dartness.cash.workflows.filing_notices import periodic_notice
from dartness.cash.workflows.financial_routing import (
    FinancialFiling,
    FinancialRouting,
    parse_filings,
)
from dartness.cash.workflows.latest import (
    BodyObservation,
    CorrectionPair,
    LatestCashResult,
    latest_cell_task,
    latest_period_rows,
    query_latest_cash,
    review_latest_cells,
    review_xbrl,
)
from dartness.cash.workflows.report import inspect_cash_report, replay_cell_review
from dartness.cash.workflows.survey import (
    CashSurveyEntry,
    attach_cash_table,
    validate_survey_universe,
)
from dartness.companies.universe import ListedCompany, _registry
from dartness.disclosures.bundle import collection_array, collection_integer, collection_object
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.history import (
    FilingHistory,
    HistoryResponse,
    _replay_pages,
    validate_history_budget,
)
from dartness.disclosures.listing import ListRequest, month_windows
from dartness.disclosures.responses import CollectionError, check_provider_error, read_archive
from dartness.disclosures.types import Disclosure
from dartness.disclosures.viewer import viewer_parameters
from dartness.finance.amounts import AmountInput
from dartness.query.contract import SEOUL, QueryRun
from dartness.subagent_handoff import RecordedSubagents
from scripts.cash_agent_reviews import AgentReviews, load_agent_reviews
from scripts.cash_review_output import CashReviewTooLarge, render_cash_review
from scripts.cash_saved_result import (
    SavedCashClaim,
    SavedCashConditions,
    read_saved_claim,
    read_saved_conditions,
    required_text,
)
from scripts.cash_workbook_verification import (
    EMPTY_WORKBOOK_NOTICE,
    OWN_CASH_BASIS_LABELS,
    TERMINAL_CASH_STATUSES,
    VIEWER_EVIDENCE_MISMATCH,
    WORKBOOK_MISMATCH,
    CashWorkbookRow,
    cash_status_counts,
    check_cash_workbook,
    expected_cash_caption,
    expected_cash_heading,
    read_cash_artifact,
    saved_review_rows,
    validate_saved_review_workbook,
)

_DIGEST = re.compile(r"[0-9a-f]{64}")
_checked_workbook = check_cash_workbook
_REPLAY_HOLDS = {DOCUMENT_VIEWER_CONFLICT, STATEMENT_CONFLICT}
_STATEMENT_MISMATCH = "cash_assembly_statement_evidence_mismatch"
_FINANCIAL_MISMATCH = "cash_assembly_financial_evidence_mismatch"
_XBRL_MISMATCH = "cash_assembly_xbrl_evidence_mismatch"
_XBRL_ENDPOINT = "fnlttXbrl.xml"
_LATEST_MISMATCH = "cash_assembly_latest_selection_mismatch"


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _digest(value: object) -> str:
    digest = required_text(value)
    if _DIGEST.fullmatch(digest) is None:
        raise ValueError("cash_assembly_expected_sha256")
    return digest


def _object_file(root: Path, name: str) -> dict[str, object]:
    return decode_cash_object(read_cash_artifact(root, name))


def _observed(value: object, day: date) -> datetime:
    observed = datetime.fromisoformat(required_text(value))
    if observed.utcoffset() is None or observed.astimezone(SEOUL).date() != day:
        raise ValueError("cash_assembly_observation_date_mismatch")
    return observed


def _identity(company: ListedCompany) -> dict[str, object]:
    return {
        "corp_code": company.corp_code,
        "current_name": company.name,
        "market": company.market,
        "stock_code": company.stock_code,
        "registry_stock_codes": list(company.registry_stock_codes),
        "registry_modified_dates": [day.isoformat() for day in company.registry_modified_dates],
    }


def _matches(row: Mapping[str, object], expected: Mapping[str, object]) -> bool:
    return all(
        type(row.get(key)) is type(value) and row.get(key) == value
        for key, value in expected.items()
    )


@dataclass(frozen=True)
class _PageRecord:
    parameters: tuple[tuple[str, str], ...]
    sha256: str
    file: str


@dataclass(frozen=True)
class _Audit:
    folder: Path
    api_calls: int
    web_calls: int
    raw: dict[tuple[str, str], str]
    profiles: dict[str, str]
    listings: dict[str, list[_PageRecord]]
    financial: dict[str, _PageRecord] = field(default_factory=dict)
    pinned_sources: dict[str, object] | None = None
    xbrl: dict[str, _PageRecord] = field(default_factory=dict)


def _api_artifact(
    endpoint: object, params: dict[str, object], filings: tuple[FinancialFiling, ...]
) -> tuple[str, str]:
    if endpoint == _XBRL_ENDPOINT:
        if set(params) != {"rcept_no", "reprt_code"} or params["reprt_code"] not in (
            "11011",
            "11012",
            "11013",
            "11014",
        ):
            raise ValueError(_XBRL_MISMATCH)
        receipt = required_text(params.get("rcept_no"))
        if not re.fullmatch(r"[0-9]{14}", receipt):
            raise ValueError(_XBRL_MISMATCH)
        return receipt, r"raw/api-[0-9]{5,}-fnlttXbrl\.xml\.zip"
    if endpoint not in ("corpCode.xml", "list.json", "document.xml", FINANCIAL_API_ENDPOINT):
        raise ValueError("cash_assembly_unknown_api_endpoint")
    pattern = rf"raw/api-[0-9]{{5,}}-{re.escape(required_text(endpoint))}"
    if endpoint == FINANCIAL_API_ENDPOINT and not any(
        params
        == {
            "corp_code": f.corp_code,
            "bsns_year": f.bsns_year,
            "reprt_code": f.reprt_code,
            "fs_div": "OFS",
        }
        for f in filings
    ):
        raise ValueError(_FINANCIAL_MISMATCH)
    if endpoint in ("list.json", FINANCIAL_API_ENDPOINT):
        return required_text(params.get("corp_code")), pattern
    identity = "registry" if endpoint == "corpCode.xml" else required_text(params.get("rcept_no"))
    return identity, pattern + r"\.zip"


def _checked_artifact(
    folder: Path, request: dict[str, object], pattern: str, files: set[str]
) -> tuple[str, str] | None:
    file = request.get("file")
    if file is None:
        if "failure" not in request:
            raise ValueError("cash_assembly_raw_response_missing")
        return None
    name = required_text(file)
    if re.fullmatch(pattern, name) is None or name in files:
        raise ValueError("cash_assembly_raw_path_or_duplicate")
    payload = read_cash_artifact(folder, name)
    digest = _digest(request.get("sha256"))
    if digest != _sha(payload) or collection_integer(request["bytes"]) != len(payload):
        raise ValueError("cash_assembly_raw_hash_or_size_mismatch")
    files.add(name)
    return name, digest


def _record_profile(
    request: dict[str, object], params: dict[str, object], profiles: dict[str, str]
) -> None:
    if "file" in request:
        raise ValueError("cash_assembly_company_profile_should_not_be_retained")
    if "sha256" in request:
        profiles[required_text(params.get("corp_code"))] = _digest(request["sha256"])


def _audit_raw(folder: Path, filings: tuple[FinancialFiling, ...]) -> _Audit:
    progress = _object_file(folder, "progress.json")
    raw: dict[tuple[str, str], str] = {}
    files: set[str] = set()
    profiles: dict[str, str] = {}
    listings: dict[str, list[_PageRecord]] = {}
    financial: dict[str, _PageRecord] = {}
    xbrl: dict[str, _PageRecord] = {}
    api_calls = web_calls = 0
    for item in collection_array(progress["requests"]):
        request = collection_object(item)
        endpoint = request.get("endpoint")
        if endpoint is None:
            web_calls += 1
            identity = required_text(request.get("url"))
            pattern = r"raw/web-[0-9]{5,}\.html"
        else:
            api_calls += 1
            params = collection_object(request["parameters"])
            if endpoint == "company.json":
                _record_profile(request, params, profiles)
                continue
            identity, pattern = _api_artifact(endpoint, params, filings)
        artifact = _checked_artifact(folder, request, pattern, files)
        if artifact is None:
            continue
        name, digest = artifact
        if endpoint in ("list.json", FINANCIAL_API_ENDPOINT, _XBRL_ENDPOINT):
            parameters = tuple((key, required_text(value)) for key, value in params.items())
            record = _PageRecord(parameters, digest, name)
            if endpoint != "list.json":
                responses = xbrl if endpoint == _XBRL_ENDPOINT else financial
                if identity in responses or "failure" in request:
                    raise ValueError(
                        _XBRL_MISMATCH if endpoint == _XBRL_ENDPOINT else _FINANCIAL_MISMATCH
                    )
                responses[identity] = record
                continue
            listings.setdefault(identity, []).append(record)
        raw[identity, digest] = name
    actual_files = {path.relative_to(folder).as_posix() for path in (folder / "raw").glob("*")}
    if files != actual_files:
        raise ValueError("cash_assembly_unrecorded_raw_file")
    return _Audit(folder, api_calls, web_calls, raw, profiles, listings, financial, xbrl=xbrl)


@dataclass(frozen=True)
class _Run:
    conditions: dict[str, object]
    minimum: Decimal
    query: QueryRun
    history_start: date
    full_period: bool = False
    filings: tuple[FinancialFiling, ...] = ()
    require_complete: bool = False
    xbrl_recheck: bool = False
    m1_evidence: bool = False

    def __post_init__(self) -> None:
        if self.m1_evidence and not self.require_complete:
            raise ValueError("cash_assembly_m1_evidence_requires_complete")


def _listing_scope(
    run: _Run, company: ListedCompany, audit: _Audit
) -> tuple[ListRequest, list[_PageRecord]]:
    records = audit.listings.get(company.corp_code)
    if not records:
        raise ValueError("cash_assembly_company_listing_evidence_missing")
    end = run.query.execution_date
    request = ListRequest(run.history_start, end, company.corp_code, full_period=run.full_period)
    windows = (
        ((request.start, request.end),) if run.full_period else month_windows(request.start, end)
    )
    window_indices = {
        (start.strftime("%Y%m%d"), stop.strftime("%Y%m%d")): i
        for i, (start, stop) in enumerate(windows)
    }
    window, page = 0, 0
    for record in records:
        params = dict(record.parameters)
        new_window = window_indices.get((params.get("bgn_de", ""), params.get("end_de", "")))
        if new_window == window + 1 and page:
            window += 1
            page = 0
        page += 1
        if (
            new_window != window
            or not _matches(
                params,
                {
                    "corp_code": company.corp_code,
                    "page_count": "100",
                    "page_no": str(page),
                    "sort": "date",
                    "sort_mth": "asc",
                    "last_reprt_at": "N",
                },
            )
            or set(params)
            != {
                "corp_code",
                "page_count",
                "page_no",
                "sort",
                "sort_mth",
                "last_reprt_at",
                "bgn_de",
                "end_de",
            }
        ):
            raise ValueError("cash_assembly_company_listing_scope_mismatch")
    return request, records


def _saved_section(audit: _Audit, url: str) -> bytes:
    files = [name for (saved_url, _), name in audit.raw.items() if url == saved_url]
    if not files:
        raise ValueError("missing_viewer_section")
    if len(files) != 1:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    return read_cash_artifact(audit.folder, files[0])


def _check_unverified_table(
    audit: _Audit, value: CashValue, main_hash: str, checked_at: datetime
) -> None:
    # Legacy records can mark a real disagreement as a broken link.
    main = read_cash_artifact(audit.folder, audit.raw[value.evidence.source_url, main_hash])
    try:
        verify_cash_viewer(value, main, lambda url: _saved_section(audit, url), checked_at)
    except ViewerAmountConflict as error:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH) from error
    except ValueError as error:
        if str(error) == VIEWER_EVIDENCE_MISMATCH:
            raise


def _pinned_table_pages(
    audit: _Audit, table: dict[str, object], value: CashValue, main_hash: str
) -> tuple[str, bytes, bytes]:
    source = value.evidence.source_url
    url = required_text(table.get("url"))
    section_hash = _digest(table.get("section_response_sha256"))
    if (
        urlsplit(url).path != "/report/viewer.do"
        or viewer_parameters(url).get("rcpNo") != [value.evidence.receipt_number]
        or _digest(table.get("main_response_sha256")) != main_hash
        or (url, section_hash) not in audit.raw
    ):
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)

    main = read_cash_artifact(audit.folder, audit.raw[source, main_hash])
    section = read_cash_artifact(audit.folder, audit.raw[url, section_hash])
    if _sha(main) != main_hash or _sha(section) != section_hash:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    return url, main, section


def _checked_table_link(
    audit: _Audit,
    table: dict[str, object],
    value: CashValue,
    main_hash: str,
    checked_at: datetime,
) -> tuple[str | None, str | None]:
    legacy = "amount_highlight" not in table
    source = value.evidence.source_url
    if table.get("status") == "unverified":
        _check_unverified_table(audit, value, main_hash, checked_at)
        if table.get("amount_highlight") is not None:
            raise ValueError(VIEWER_EVIDENCE_MISMATCH)
        table["amount_highlight"] = None
        return None, source if legacy else None
    if table.get("status") != "verified_table_section":
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)

    url, main, section = _pinned_table_pages(audit, table, value, main_hash)
    try:
        checked = verify_cash_viewer(value, main, lambda _: section, checked_at)
    except ViewerAmountConflict as error:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH) from error
    except ValueError as error:
        if not legacy:
            raise ValueError(VIEWER_EVIDENCE_MISMATCH) from error
        # Older results can keep their financial outcome if replay cannot recover a location.
        table["amount_highlight"] = None
        return None, url
    if checked.url != url:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    highlight = checked.to_dict().get("amount_highlight")
    if not legacy and table["amount_highlight"] != highlight:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    table["amount_highlight"] = highlight
    return checked.highlight_url, url if legacy else checked.highlight_url


def _checked_claim(
    result: dict[str, object],
    report: dict[str, object],
    entry: dict[str, object],
    run: _Run,
) -> SavedCashClaim:
    claim = read_saved_claim(
        result,
        report,
        entry,
        SavedCashConditions(run.query, run.minimum, "standalone"),
    )
    if (
        (claim.statement == "cash_flow") != claim.locator.startswith("TABLE-GROUP[{XBRL}CF_")
        or result.get("latest_correction_verified") is not True
        or result.get("executed_at") != run.query.executed_at.isoformat()
        or report.get("checked_at") != run.query.executed_at.isoformat()
    ):
        raise ValueError("cash_assembly_confirmed_result_mismatch")
    return claim


def _checked_listing(
    result: dict[str, object],
    report: dict[str, object],
    receipt: str,
    request: ListRequest,
    pages: list[_PageRecord],
    audit: _Audit,
) -> dict[str, Disclosure]:
    listing = collection_object(result.get("history"))
    responses = collection_array(listing.get("response_sha256"))
    if (
        responses != [p.sha256 for p in pages]
        or listing.get("full_period", False) is not request.full_period
        or not _matches(
            listing,
            {
                "start": request.start.isoformat(),
                "end": request.end.isoformat(),
                "corp_code": request.corp_code,
            },
        )
    ):
        raise ValueError("cash_assembly_listing_evidence_missing")
    captured = tuple(
        HistoryResponse(p.parameters, read_cash_artifact(audit.folder, p.file), p.sha256)
        for p in pages
    )
    listed = {item.receipt: item for item in _replay_pages(request, captured, None).items}
    if (
        receipt not in listed
        or listed[receipt].corp_code != request.corp_code
        or report.get("published_on") != listed[receipt].filed_on.isoformat()
    ):
        raise ValueError("cash_assembly_selected_receipt_outside_listing")
    return listed


def _selected_document(
    result: dict[str, object],
    report: dict[str, object],
    receipt: str,
    company: ListedCompany,
    listed: dict[str, Disclosure],
    audit: _Audit,
) -> tuple[bytes, bytes, str, str]:
    source = listed[receipt].source_url
    selected_archive = None
    for item in collection_array(result.get("input_archives")):
        archive = collection_object(item)
        archive_receipt = required_text(archive.get("receipt"))
        key = archive_receipt, _digest(archive.get("archive_sha256"))
        if (
            key not in audit.raw
            or archive.get("corp_code") != company.corp_code
            or archive_receipt not in listed
        ):
            raise ValueError("cash_assembly_archive_evidence_missing")
        if archive_receipt == receipt:
            if selected_archive is not None:
                raise ValueError("cash_assembly_duplicate_selected_archive")
            selected_archive = audit.raw[key]
    if selected_archive is None:
        raise ValueError("cash_assembly_archive_evidence_missing")
    archive_bytes = read_cash_artifact(audit.folder, selected_archive)
    document = read_archive(archive_bytes).get(receipt + ".xml")
    validity = collection_object(result.get("validity"))
    main_hash = _digest(validity.get("body_response_sha256"))
    if document is None:
        raise ValueError("cash_assembly_selected_document_or_body_mismatch")
    document_hash = _sha(document)
    if (
        document_hash != _digest(report.get("document_sha256"))
        or (source, main_hash) not in audit.raw
        or receipt not in collection_array(validity.get("family_receipts"))
    ):
        raise ValueError("cash_assembly_selected_document_or_body_mismatch")

    return archive_bytes, document, document_hash, main_hash


def _check_statement_evidence(
    report: dict[str, object],
    value: CashValue,
    document: bytes,
    checked_at: datetime,
    report_code: str,
) -> None:
    """Even a legacy match must survive comparison with the archived cash flow."""
    if value.source_statement != "balance_sheet":
        if "statement_comparison" in report:
            raise ValueError(_STATEMENT_MISMATCH)
        return
    comparison = compare_statements(document, value, checked_at, report_code=report_code)
    if comparison.status == "mismatch" or (
        "statement_comparison" in report and report["statement_comparison"] != comparison.to_dict()
    ):
        raise ValueError(_STATEMENT_MISMATCH)


def _replay_cash_value(
    claim: SavedCashClaim,
    result: dict[str, object],
    report: dict[str, object],
    filing: Disclosure,
    document: bytes,
    document_hash: str,
    executed_at: datetime,
) -> CashValue:
    query = CashQuery(filing.corp_code, claim.as_of)
    cover = read_native_metadata(document, periodic=True)
    section = find_cash_source(
        document, filing.corp_code, claim.basis, report_code=cover.report_code
    )
    evidence = CashEvidence(
        claim.source,
        document_hash,
        section.locator,
        "현금흐름표" if claim.statement == "cash_flow" else "재무상태표",
        claim.receipt,
    )
    value = extract_document_cash(query, document, section, claim.basis, evidence, executed_at)
    if (
        not isinstance(value, CashValue)
        or value.source_statement != claim.statement
        or value.raw_amount != claim.raw_amount
        or value.amount_krw != claim.amount
        or value.evidence.locator != claim.locator
        or section.sha256 != report.get("section_sha256")
        or not claim.as_of <= cover.period_end <= filing.filed_on
        or (
            result.get("run_scope") == "captured_history_latest_period_family"
            and claim.as_of != cover.period_end
        )
        or report.get("issuer_krw_translation")
        != (value.issuer_krw_translation.to_dict() if value.issuer_krw_translation else None)
    ):
        raise ValueError("cash_assembly_confirmed_source_statement_mismatch")
    _check_statement_evidence(report, value, document, executed_at, cover.report_code)
    return value


def _check_held_amounts(
    reason: str,
    original: CashReportResult,
    report: dict[str, object],
    audit: _Audit,
    main_hash: str,
) -> None:
    if reason == STATEMENT_CONFLICT:
        if original.failure != reason or original.to_dict() != report:
            raise ValueError(_STATEMENT_MISMATCH)
        return
    if not isinstance(original.value, CashValue):
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    main = read_cash_artifact(audit.folder, audit.raw[original.disclosure.source_url, main_hash])
    checked, _ = attach_verified_viewer(
        original,
        None,
        main,
        lambda url: _saved_section(audit, url),
        original.checked_at,
    )
    replayed = checked.to_dict()
    if "statement_comparison" not in report:
        # Older viewer holds predate this optional check. Both amounts still replay above.
        replayed.pop("statement_comparison", None)
    if checked.failure != reason or replayed != report:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)


def _check_review(
    entry: dict[str, object],
    company: ListedCompany,
    run: _Run,
    audit: _Audit,
    request: ListRequest,
    pages: list[_PageRecord],
) -> None:
    reason = required_text(entry.get("reason"))
    if entry.get("query_result") is None and reason not in _REPLAY_HOLDS:
        return
    review = collection_object(entry.get("query_result"))
    if review.get("status") != "needs_review":
        raise ValueError("cash_assembly_unverified_review")
    if reason not in _REPLAY_HOLDS:
        if review.get("selected_report") is not None:
            raise ValueError("cash_assembly_unverified_review")
        return

    # A selected report can be retained on hold only if both saved amounts replay.
    receipt = required_text(review.get("selected_receipt"))
    report = collection_object(review.get("selected_report"))
    listed = _checked_listing(review, report, receipt, request, pages, audit)
    filing = listed[receipt]
    archive, document, _, main_hash = _selected_document(
        review, report, receipt, company, listed, audit
    )
    basis = next((b for b in bases_for_scope("standalone") if b == review.get("basis")), None)
    cover = read_native_metadata(document, periodic=True)
    native = collection_object(report.get("document_amount"))
    as_of = date.fromisoformat(required_text(native.get("as_of")))
    if (
        basis is None
        or review.get("reason") != reason
        or not as_of <= cover.period_end <= filing.filed_on
        or (
            review.get("run_scope") == "captured_history_latest_period_family"
            and as_of != cover.period_end
        )
    ):
        raise ValueError("cash_assembly_unverified_review")
    checked_at = run.query.executed_at
    original = inspect_cash_report(
        filing,
        CashQuery(company.corp_code, as_of),
        basis,
        run.minimum,
        archive,
        checked_at,
        report_code=cover.report_code,
    )
    _check_held_amounts(reason, replace(original, request_run=run.query), report, audit, main_hash)


def _saved_history(
    result: dict[str, object],
    run: _Run,
    audit: _Audit,
    request: ListRequest,
    pages: list[_PageRecord],
) -> FilingHistory:
    listing = collection_object(result.get("history"))
    day = run.query.execution_date
    return FilingHistory(
        request,
        tuple(
            HistoryResponse(p.parameters, read_cash_artifact(audit.folder, p.file), p.sha256)
            for p in pages
        ),
        _observed(listing.get("started_at"), day),
        _observed(listing.get("collected_at"), day),
        validate_history_budget(listing.get("max_requests", 10)),
    )


def _saved_reports(
    result: dict[str, object], listed: dict[str, Disclosure], audit: _Audit
) -> tuple[StoredCashReport, ...]:
    reports = []
    for item in collection_array(result.get("input_archives")):
        source = collection_object(item)
        receipt = required_text(source.get("receipt"))
        path = audit.raw.get((receipt, _digest(source.get("archive_sha256"))))
        if path is None or receipt not in listed:
            raise ValueError("cash_assembly_archive_evidence_missing")
        reports.append(StoredCashReport(listed[receipt], read_cash_artifact(audit.folder, path)))
    return tuple(reports)


def _saved_bodies(
    result: dict[str, object], reports: tuple[StoredCashReport, ...], run: _Run, audit: _Audit
) -> tuple[tuple[BodyObservation, ...], tuple[CorrectionPair, ...]]:
    validity = collection_object(result.get("validity"))
    day = run.query.execution_date
    urls = {r.disclosure.receipt: r.disclosure.source_url for r in reports}

    def body(value: object, observed: object) -> BodyObservation:
        receipt = required_text(value)
        if receipt not in urls:
            raise ValueError(_FINANCIAL_MISMATCH)
        return BodyObservation(
            receipt, _saved_section(audit, urls[receipt]), _observed(observed, day)
        )

    receipt = result.get("selected_receipt") or validity.get("receipt")
    selected = body(receipt, validity.get("body_observed_at"))
    if "correction_binding" not in validity:
        return (selected,), ()
    # The correction observation pins both bodies as well as the errata page.
    binding = collection_object(validity["correction_binding"])
    web = collection_object(binding.get("web_observation"))
    original = body(web.get("original_receipt"), web.get("observed_at"))
    url = required_text(web.get("errata_url"))
    evidence = CorrectionWebInputs(
        original.payload, selected.payload, _saved_section(audit, url), url, original.observed_at
    )
    return (selected, original), (CorrectionPair(original.receipt, selected.receipt, evidence),)


def _needs_latest_selection(
    run: _Run, claim: SavedCashClaim, listed: dict[str, Disclosure]
) -> bool:
    """Do not parse every ordinary balance sheet twice to detect an erased XBRL check."""
    if run.require_complete:
        return True
    if not run.xbrl_recheck:
        return False
    filing = listed[claim.receipt]
    # The native replay below independently requires the claimed locator to match.
    return (
        not claim.locator.startswith("TABLE-GROUP[{XBRL}BS_S]")
        or filing.report_name.startswith("[")
        or "정" in filing.remarks
        or any(periodic_notice(row.report_name) for row in listed.values())
    )


def _current_family(
    receipt: str,
    basis: CashBasis,
    listed: dict[str, Disclosure],
    reports: tuple[StoredCashReport, ...],
) -> tuple[StoredCashReport, ...]:
    """Historical captures can contain unrelated older filings alongside the latest family."""
    latest = {row.receipt for row in latest_period_rows(tuple(listed.values()), basis=basis)}
    receipts = {r.disclosure.receipt for r in reports}
    if receipt not in latest or len(receipts) != len(reports) or not latest <= receipts:
        raise ValueError(_LATEST_MISMATCH)
    return tuple(r for r in reports if r.disclosure.receipt in latest)


def _additional_evidence(source: CashReportResult, checked: LatestCashResult) -> bool:
    """Only count comparisons recomputed from raw bytes, never a saved label or viewer."""
    comparison = source.statement_comparison
    if comparison is not None:
        # Another source can confirm the balance without resolving the closing cell we found.
        if comparison.reason == CLOSING_AMOUNT_UNVERIFIED:
            return False
        if comparison.status == "matched":
            return True
    api = checked.financial_api
    if (
        api is not None
        and api.document_amount_check == "matched"
        and api.fallback_reason is None
        and api.review_reason is None
        and api.report.document_value is not None
        and api.report.api_response_sha256 is not None
    ):
        return True
    # An absent XBRL response only qualifies if replay verified two native statements.
    xbrl = (checked.validity or {}).get("xbrl")
    return isinstance(xbrl, dict) and xbrl.get("status") in ("matched", "native_pair")


def _verify_current_decision(
    run: _Run, native: LatestCashResult | None, checked: LatestCashResult
) -> None:
    if not run.require_complete or checked.status == "needs_review":
        return
    if native is None or native.report is None or checked.report is None:
        raise ValueError(_LATEST_MISMATCH)
    source, selected = native.report, checked.report
    if (
        native.selected_metadata is None
        or native.selected_metadata.period_end != selected.query.as_of
        or native.selected_candidate != checked.selected_candidate
        or native.status != checked.status
        or not isinstance(source.value, CashValue)
        or not isinstance(selected.value, CashValue)
        or source.value.amount_krw != selected.value.amount_krw
    ):
        raise ValueError(_LATEST_MISMATCH)
    if run.m1_evidence and not _additional_evidence(source, checked):
        raise ValueError("cash_assembly_independent_evidence_required")


def _verify_latest_selection(
    result: dict[str, object],
    claim: SavedCashClaim,
    listed: dict[str, Disclosure],
    history: FilingHistory,
    run: _Run,
    audit: _Audit,
) -> None:
    """Replay the latest period and its corrections without requiring unrelated older filings."""
    reports = _saved_reports(result, listed, audit)
    relevant = _current_family(claim.receipt, claim.basis, listed, reports)
    bodies, pairs = _saved_bodies(result, relevant, run, audit)
    replay = query_latest_cash(
        run.query,
        listed[claim.receipt].corp_code,
        claim.basis,
        run.minimum,
        history,
        relevant,
        bodies,
        pairs,
        latest_period_only=True,
    )
    if run.xbrl_recheck and expected_xbrl(replay) is not None:
        raise ValueError(_XBRL_MISMATCH)
    if not run.require_complete and replay.reason == "latest_period_current_column_required":
        return
    if (
        replay.report is None
        or replay.report.disclosure.receipt != claim.receipt
        or replay.report.query.as_of != claim.as_of
        or not isinstance(replay.report.value, CashValue)
        or replay.report.value.amount_krw != claim.amount
        or replay.status != result.get("status")
        or replay.to_dict()["validity"] != result.get("validity")
    ):
        raise ValueError(_LATEST_MISMATCH)
    if run.require_complete and audit.pinned_sources is not None:
        table = _saved_financial_table(replay.report, bodies, audit)
        _check_paired_sources(audit, history.request.corp_code, history, reports, pairs, table)
    _verify_current_decision(run, replay, replay)


def _pinned_digest(audit: _Audit, value: object) -> str:
    digest = _digest(value)
    if _sha(read_cash_artifact(audit.folder, f"checkpoint/blobs/{digest}")) != digest:
        raise ValueError(_FINANCIAL_MISMATCH)
    return digest


def _check_pinned_correction(
    audit: _Audit, pinned: object, pairs: tuple[CorrectionPair, ...]
) -> None:
    if not pairs and pinned is None:
        return
    if len(pairs) != 1:
        raise ValueError(_LATEST_MISMATCH)
    (pair,) = pairs
    digest = _sha(pair.web.errata_html)
    if pinned != {
        "original_receipt": pair.original_receipt,
        "correction_receipt": pair.correction_receipt,
        "errata_url": pair.web.errata_url,
        "errata_blob": digest,
        "observed_at": pair.web.observed_at.isoformat(),
    }:
        raise ValueError(_LATEST_MISMATCH)
    _pinned_digest(audit, digest)


def _check_paired_sources(
    audit: _Audit,
    code: str,
    history: FilingHistory,
    reports: tuple[StoredCashReport, ...],
    pairs: tuple[CorrectionPair, ...],
    table: bytes | None,
) -> None:
    """Check both sides of a comparison against the initial, externally pinned batch."""
    if audit.pinned_sources is None:
        return
    source = collection_object(audit.pinned_sources.get(code))
    pages = [
        {"parameters": dict(page.parameters), "blob": page.sha256, "sha256": page.sha256}
        for page in history.responses
    ]
    archives = [{"receipt": r.disclosure.receipt, "blob": _sha(r.archive)} for r in reports]
    if source.get("responses") != pages or source.get("reports") != archives:
        raise ValueError(_FINANCIAL_MISMATCH)
    for item in pages + archives:
        _pinned_digest(audit, item["blob"])
    urls = {r.disclosure.receipt: r.disclosure.source_url for r in reports}
    for raw in collection_array(source.get("bodies")):
        body = collection_object(raw)
        url = urls[required_text(body.get("receipt"))]
        if _sha(_saved_section(audit, url)) != _pinned_digest(audit, body.get("blob")):
            raise ValueError(_FINANCIAL_MISMATCH)
    _check_pinned_correction(audit, source.get("same_day_correction"), pairs)
    if source.get("table") != (_sha(table) if table is not None else None):
        raise ValueError(_FINANCIAL_MISMATCH)
    if table is not None:
        _pinned_digest(audit, source["table"])


def _saved_financial_table(
    report: CashReportResult, bodies: tuple[BodyObservation, ...], audit: _Audit
) -> bytes | None:
    selected = [body for body in bodies if body.receipt == report.disclosure.receipt]
    if len(selected) != 1:
        raise ValueError(_LATEST_MISMATCH)
    try:
        url = cash_statement_viewer_url(
            selected[0].payload,
            report.disclosure.receipt,
            report.disclosure.corp_code,
            report.basis,
            source_statement=report.value.source_statement
            if isinstance(report.value, CashValue)
            else "balance_sheet",
        )
    except ValueError:
        # A missing table link does not confirm or contradict a reported amount.
        return None
    return _saved_section(audit, url) if any(key == url for key, _ in audit.raw) else None


def _saved_xbrl(audit: _Audit, code: str, result: dict[str, object]) -> XbrlSource | None:
    """Bind an XBRL archive separately from the native ZIP for the same receipt."""
    validity = collection_object(result.get("validity") or {})
    pinned = None
    if audit.pinned_sources is not None:
        pinned = collection_object(audit.pinned_sources.get(code, {})).get("xbrl")
    if "xbrl" not in validity:
        receipt = result.get("selected_receipt") or validity.get("receipt")
        if pinned is not None or (isinstance(receipt, str) and receipt in audit.xbrl):
            raise ValueError(_XBRL_MISMATCH)
        return None
    evidence = collection_object(validity["xbrl"])
    receipt = required_text(evidence.get("receipt"))
    report_code = required_text(evidence.get("report_code"))
    record = audit.xbrl.get(receipt)
    if (
        record is None
        or dict(record.parameters) != {"rcept_no": receipt, "reprt_code": report_code}
        or record.sha256 != evidence.get("archive_sha256")
    ):
        raise ValueError(_XBRL_MISMATCH)
    if audit.pinned_sources is not None:
        if pinned != {"receipt": receipt, "report_code": report_code, "blob": record.sha256}:
            raise ValueError(_XBRL_MISMATCH)
        _pinned_digest(audit, record.sha256)
    payload = read_cash_artifact(audit.folder, record.file)
    try:
        check_provider_error(_XBRL_ENDPOINT, payload)
    except CollectionError as error:
        raise ValueError(_XBRL_MISMATCH) from error
    return XbrlSource(receipt, report_code, payload)


def _check_xbrl_coverage(
    audit: _Audit, entries: list[dict[str, object]], *, completed: bool
) -> None:
    """An interrupted run can have captured a response beyond its completed prefix."""
    if not completed or not audit.xbrl:
        return
    receipts = []
    for entry in entries:
        result = collection_object(entry.get("query_result") or {})
        validity = collection_object(result.get("validity") or {})
        if "xbrl" in validity:
            evidence = collection_object(validity["xbrl"])
            receipts.append(required_text(evidence.get("receipt")))
    if sorted(receipts) != sorted(audit.xbrl):
        raise ValueError(_XBRL_MISMATCH)


def _saved_financial_route(
    audit: _Audit, run: _Run, code: str, result: dict[str, object], xbrl: XbrlSource | None
) -> FinancialRouting | None:
    record = audit.financial.get(code)
    # XBRL can put a previously selected report on hold after the financial API request.
    if (result.get("selected_report") is None and xbrl is None) or not any(
        filing.corp_code == code for filing in run.filings
    ):
        if record is not None or "financial_api" in result:
            raise ValueError(_FINANCIAL_MISMATCH)
        return None

    def fetch(endpoint: str, params: dict[str, str]) -> bytes:
        if (
            endpoint != FINANCIAL_API_ENDPOINT
            or record is None
            or params != dict(record.parameters)
        ):
            # ValueError is a recoverable API parsing error. Missing evidence must stop replay.
            raise CollectionError(_FINANCIAL_MISMATCH)
        payload = read_cash_artifact(audit.folder, record.file)
        check_provider_error(endpoint, payload)
        return payload

    return FinancialRouting(run.filings, fetch)


def _check_xbrl_request(
    native: LatestCashResult,
    latest_only: bool,
    xbrl: XbrlSource | None,
    basis: CashBasis,
    bodies: tuple[BodyObservation, ...],
) -> None:
    if latest_only and native.validity is None:
        raise ValueError(_LATEST_MISMATCH)
    requested = (xbrl.receipt, xbrl.report_code) if xbrl else None
    expected = expected_xbrl(native)
    if expected is None and requested is not None:
        # New runs also keep XBRL for a hold that an agent can review. Older runs have none.
        expected = review_xbrl(native, basis, bodies)
    if expected != requested:
        raise ValueError(_XBRL_MISMATCH)


def _replay_crosschecks(
    entry: dict[str, object],
    company: ListedCompany,
    run: _Run,
    audit: _Audit,
    request: ListRequest,
    pages: list[_PageRecord],
) -> LatestCashResult | None:
    """Replay saved responses and detect removed checks using the pinned run settings."""
    result = collection_object(entry["query_result"]) if entry.get("query_result") else {}
    xbrl = _saved_xbrl(audit, company.corp_code, result)
    financial = _saved_financial_route(audit, run, company.corp_code, result, xbrl)
    if (
        financial is None
        and xbrl is None
        and not (
            run.xbrl_recheck and entry.get("status") == "needs_review" and result.get("validity")
        )
    ):
        return None
    history = _saved_history(result, run, audit, request, pages)
    basis = next((b for b in bases_for_scope("standalone") if b == result.get("basis")), None)
    if basis is None:
        raise ValueError(_FINANCIAL_MISMATCH)
    try:
        listed = {item.receipt: item for item in history.replay(run.query.executed_at).items}
        reports = _saved_reports(result, listed, audit)
        bodies, pairs = _saved_bodies(result, reports, run, audit)
        inputs = (run.query, company.corp_code, basis, run.minimum, history)
        latest_only = result.get("run_scope") == "captured_history_latest_period_family"
        relevant = (
            _current_family(required_text(result.get("selected_receipt")), basis, listed, reports)
            if run.require_complete and not latest_only and entry.get("status") != "needs_review"
            else reports
        )
        native = (
            query_latest_cash(*inputs, relevant, bodies, pairs, latest_period_only=True)
            if run.xbrl_recheck or run.require_complete
            else None
        )
        if run.xbrl_recheck and native is not None:
            # Collection decides whether to request XBRL before using the financial API.
            # A saved API conflict or a changed scope must not hide a missing request.
            _check_xbrl_request(native, latest_only, xbrl, basis, bodies)
        if financial is None and xbrl is None:
            # Ordinary document-only results retain the existing checks for legacy workbooks.
            return None
        if financial is None and native is not None and xbrl is not None:
            replay = apply_xbrl(native, xbrl)
        else:
            replay = query_latest_cash(
                *inputs,
                reports,
                bodies,
                pairs,
                financial_api=financial,
                latest_period_only=latest_only,
                xbrl=xbrl,
            )
    except CollectionError as error:
        raise ValueError(_FINANCIAL_MISMATCH) from error
    record = audit.financial.get(company.corp_code)
    digest = replay.financial_api.response_sha256 if replay.financial_api else None
    if (replay.report is None and xbrl is None) or digest != (record.sha256 if record else None):
        raise ValueError(_FINANCIAL_MISMATCH)
    table = _saved_financial_table(replay.report, bodies, audit) if replay.report else None
    _check_paired_sources(audit, company.corp_code, history, reports, pairs, table)
    checked = attach_cash_table(replay, bodies, table)
    expected = CashSurveyEntry(company, result=checked).to_dict()
    if json.dumps(expected, sort_keys=True) != json.dumps(entry, sort_keys=True):
        raise ValueError(_XBRL_MISMATCH if xbrl else _FINANCIAL_MISMATCH)
    _verify_current_decision(run, native, checked)
    return checked


def _checked_row(
    entry: dict[str, object], company: ListedCompany, run: _Run, audit: _Audit
) -> CashWorkbookRow | None:
    if not _matches(entry, _identity(company)):
        raise ValueError("cash_assembly_roster_company_mismatch")
    status = entry.get("status")
    if status not in TERMINAL_CASH_STATUSES:
        raise ValueError("cash_assembly_processed_outcome_required")
    request, pages = _listing_scope(run, company, audit)
    checked = _replay_crosschecks(entry, company, run, audit, request, pages)
    if status == "needs_review":
        if checked is None:
            _check_review(entry, company, run, audit, request, pages)
        return None

    result = collection_object(entry.get("query_result"))
    report = collection_object(result.get("selected_report"))
    claim = _checked_claim(result, report, entry, run)
    replayed = checked.report if checked else None
    if replayed is not None:
        if not isinstance(replayed.value, CashValue):
            raise ValueError(_FINANCIAL_MISMATCH)
        filing, value = replayed.disclosure, replayed.value
        url = worker_url = replayed.viewer_link.highlight_url if replayed.viewer_link else None
    else:
        listed = _checked_listing(result, report, claim.receipt, request, pages, audit)
        if _needs_latest_selection(run, claim, listed):
            history = _saved_history(result, run, audit, request, pages)
            _verify_latest_selection(result, claim, listed, history, run, audit)
        filing = listed[claim.receipt]
        _, document, document_hash, main_hash = _selected_document(
            result, report, claim.receipt, company, listed, audit
        )
        table = collection_object(report.get("table_link"))
        value = _replay_cash_value(
            claim, result, report, filing, document, document_hash, run.query.executed_at
        )
        url, worker_url = _checked_table_link(audit, table, value, main_hash, run.query.executed_at)
        if url is not None and report.get("issuer_krw_translation") is not None:
            raise ValueError(VIEWER_EVIDENCE_MISMATCH)
        report["context"] = value.evidence.context
        report["table_link"] = table
        result["selected_report"] = report
        entry["query_result"] = result
    if status == "document_non_match":
        return None
    return _workbook_row(
        company,
        run,
        filing,
        claim.basis,
        value,
        (url, worker_url),
        claim.document,
        replayed.issuer_krw_translation if replayed else value.issuer_krw_translation,
    )


def _workbook_row(
    company: ListedCompany,
    run: _Run,
    filing: Disclosure,
    basis: CashBasis,
    value: CashValue,
    links: tuple[str | None, str | None],
    document: AmountInput | None,
    translation: IssuerKrwTranslation | None,
) -> CashWorkbookRow:
    url, worker_url = links
    cash_flow = value.source_statement == "cash_flow"
    return CashWorkbookRow(
        company.name,
        _numeric_eok(value.amount_krw),
        expected_cash_caption(
            value.as_of,
            run.query.anchor_date,
            OWN_CASH_BASIS_LABELS[basis],
            translated=translation is not None,
            cash_flow=cash_flow,
        ),
        url,
        worker_url,
        cash_match_note(
            value.raw_amount,
            value.amount_krw,
            filing.filed_on,
            filing.receipt,
            url,
            cash_flow=cash_flow,
            locator=value.evidence.locator,
            document=document,
            translation=translation,
        ),
        cash_flow,
    )


def _review_cross_checked(run: _Run, recovered: LatestCashResult, xbrl: XbrlSource | None) -> bool:
    """M1 needs a second source for a recovered amount exactly as it does for any other amount."""
    if not run.m1_evidence:
        return True
    if xbrl is None and expected_xbrl(recovered) is not None:
        return False
    return recovered.report is not None and _additional_evidence(recovered.report, recovered)


@dataclass
class HeldTasks:
    """Collect the reading tasks of held companies while their saved sources are verified."""

    tasks: dict[str, CellTask] = field(default_factory=dict)
    held: int = 0


def _replay_hold(
    entry: dict[str, object], company: ListedCompany, run: _Run, audit: _Audit
) -> tuple[LatestCashResult, CashBasis, tuple[BodyObservation, ...]] | None:
    """Rebuild a hold from archived sources. Call only after `_checked_row` has verified them."""
    result = collection_object(entry.get("query_result") or {})
    code = company.corp_code
    basis = next((b for b in bases_for_scope("standalone") if b == result.get("basis")), None)
    if (
        entry.get("status") != "needs_review"
        or not result.get("validity")
        or basis is None
        or any(filing.corp_code == code for filing in run.filings)
    ):
        return None
    request, pages = _listing_scope(run, company, audit)
    history = _saved_history(result, run, audit, request, pages)
    listed = {item.receipt: item for item in history.replay(run.query.executed_at).items}
    reports = _saved_reports(result, listed, audit)
    bodies, pairs = _saved_bodies(result, reports, run, audit)
    replay = query_latest_cash(
        run.query,
        code,
        basis,
        run.minimum,
        history,
        reports,
        bodies,
        pairs,
        latest_period_only=True,
    )
    return replay, basis, bodies


def recover_held_row(
    entry: dict[str, object],
    company: ListedCompany,
    run: _Run,
    audit: _Audit,
    record: RecordedSubagents,
) -> tuple[dict[str, object], CashWorkbookRow | None] | None:
    """Replay an agent-located amount against the archived filing; None keeps the hold."""
    hold = _replay_hold(entry, company, run, audit)
    if hold is None:
        return None
    held, basis, bodies = hold
    recovered = review_latest_cells(held, basis, bodies, replay_cell_review(record))
    if recovered is None or recovered.status == "needs_review":
        return None
    result = collection_object(entry["query_result"])
    xbrl = _saved_xbrl(audit, company.corp_code, result)
    if xbrl is not None:
        recovered = apply_xbrl(recovered, xbrl)
    if recovered.report is None or not _review_cross_checked(run, recovered, xbrl):
        return None
    table = _saved_financial_table(recovered.report, bodies, audit)
    checked = attach_cash_table(recovered, bodies, table)
    report = checked.report
    if (
        checked.status == "needs_review"
        or report is None
        or report.cell_review_audit is None
        or not isinstance(report.value, CashValue)
    ):
        return None
    row = CashSurveyEntry(company, result=checked).to_dict()
    row["agent_review"] = {
        "previous_status": "needs_review",
        "previous_reason": entry.get("reason"),
        "xbrl": "checked" if xbrl is not None else "not_captured",
    }
    if checked.status == "document_non_match":
        return row, None
    link = report.viewer_link.highlight_url if report.viewer_link else None
    return row, _workbook_row(
        company, run, report.disclosure, basis, report.value, (link, link), None, None
    )


def _apply_reviews(
    entries: list[dict[str, object]],
    companies: tuple[ListedCompany, ...],
    run: _Run,
    audit: _Audit,
    rows: list[tuple[CashWorkbookRow, Comment]],
    reviews: AgentReviews | HeldTasks | None,
) -> tuple[list[dict[str, object]], list[tuple[CashWorkbookRow, Comment]]]:
    """Merge recovered rows in roster order. The saved source files stay unchanged."""
    if reviews is None:
        return entries, rows
    if isinstance(reviews, HeldTasks):
        for entry, company in zip(entries, companies, strict=True):
            if entry["status"] != "needs_review":
                continue
            reviews.held += 1
            hold = _replay_hold(entry, company, run, audit)
            task = latest_cell_task(*hold) if hold else None
            if task is not None:
                reviews.tasks[company.corp_code] = task
        return entries, rows
    pending = iter(rows)
    merged, sheet = [], []
    for entry, company in zip(entries, companies, strict=True):
        if entry["status"] == "document_match":
            sheet.append(next(pending))
        record = reviews.records.get(company.corp_code)
        recovered = recover_held_row(entry, company, run, audit, record) if record else None
        if recovered is not None:
            entry, row = recovered
            if row is not None:
                sheet.append((row, Comment(row.note, "Dartness")))
        merged.append(entry)
    return merged, sheet


def _review_summary(
    reviews: AgentReviews, original: list[dict[str, object]], entries: list[dict[str, object]]
) -> dict[str, object]:
    """Reject answers for companies that were never on hold, then count what was confirmed."""
    held = {entry["corp_code"] for entry in original if entry["status"] == "needs_review"}
    if reviews.records.keys() - held:
        raise ValueError("cash_agent_review_company_not_held")
    return {
        "reviewed": len(reviews.records),
        "confirmed": sum("agent_review" in entry for entry in entries),
        "record_sha256": list(reviews.sha256),
    }


@dataclass(frozen=True)
class _Root:
    run: _Run
    roster: tuple[ListedCompany, ...]
    report: dict[str, object]
    survey: dict[str, object]
    processed: list[dict[str, object]]
    workbook_rows: list[tuple[CashWorkbookRow, Comment]]
    audit: _Audit
    original: list[dict[str, object]]


def _check_root_financial(checkpoint: dict[str, object], audit: _Audit) -> None:
    """Bind the root's raw responses to requests in the externally pinned checkpoint."""
    pinned = collection_object(checkpoint.get("financial", {})).copy()
    for record in audit.financial.values():
        key = financial_request_key(FINANCIAL_API_ENDPOINT, dict(record.parameters))
        if key not in pinned:
            # CashCheckpoint.save_financial omits malformed and non-cacheable responses.
            try:
                response = _object_file(audit.folder, record.file)
            except CheckpointError:
                response = {}
            if response.get("status") not in ("000", "013"):
                continue
            raise ValueError(_FINANCIAL_MISMATCH)
        blob = collection_object(pinned.pop(key)).get("blob")
        if _pinned_digest(audit, blob) != record.sha256:
            raise ValueError(_FINANCIAL_MISMATCH)
    if pinned:
        raise ValueError(_FINANCIAL_MISMATCH)


def _verify_registry(
    audit: _Audit, digest: str, day: date, roster: tuple[ListedCompany, ...]
) -> None:
    payload = read_cash_artifact(audit.folder, audit.raw["registry", digest])
    candidates = _registry(payload, day)
    if _sha(payload) != digest or candidates.keys() != audit.profiles.keys():
        raise ValueError("cash_assembly_registry_coverage_mismatch")
    for company in roster:
        registrations = candidates[company.corp_code]
        if (
            tuple(sorted(stock for stock, _ in registrations)) != company.registry_stock_codes
            or tuple(sorted({d for _, d in registrations})) != company.registry_modified_dates
        ):
            raise ValueError("cash_assembly_registry_coverage_mismatch")


def _load_root(
    folder: Path,
    pin: str,
    history_start: date,
    *,
    require_complete: bool,
    m1_evidence: bool = False,
    reviews: AgentReviews | HeldTasks | None = None,
) -> _Root:
    checkpoint_bytes = read_cash_artifact(folder, "checkpoint/checkpoint.json")
    if _sha(checkpoint_bytes) != _digest(pin):
        raise ValueError("cash_assembly_root_pin_mismatch")
    checkpoint = decode_cash_object(checkpoint_bytes)
    if checkpoint.get("version") != "cash-checkpoint-v1":
        raise ValueError("cash_assembly_unsupported_checkpoint")
    universe = _snapshot(checkpoint["universe"])
    roster = tuple(sorted(universe.companies, key=lambda company: company.corp_code))
    report = _object_file(folder, "report.json")
    survey = collection_object(report["survey"])
    intake = collection_object(report["intake"])
    day = universe.execution_date
    saved = read_saved_conditions(survey, intake)
    query, minimum = saved.query, saved.minimum
    age = query.request.max_age_months
    include_review = query.request.include_review
    validate_survey_universe(query, universe)
    conditions = {
        "roster_sha256": pin,
        "registry_sha256": universe.registry_sha256,
        "code_sha256": _digest(checkpoint["code_sha256"]),
        "plan_sha256": _digest(checkpoint["plan_sha256"]),
        "intake_sha256": _digest(intake["intake_sha256"]),
        "execution_date": day.isoformat(),
        "history_start": history_start.isoformat(),
        "scope": "standalone",
        "max_age_months": age,
        "minimum_krw": str(minimum),
        "universe_count": len(roster),
    }
    survey_universe = collection_object(survey.get("universe"))
    filings = checkpoint.get("financial_api_filings", [])
    settings = collection_object(intake.get("execution_limits", {}))
    if settings.get("financial_api_filings", []) != filings:
        raise ValueError(_FINANCIAL_MISMATCH)
    run = _Run(
        conditions,
        minimum,
        query,
        history_start,
        filings=parse_filings(filings),
        require_complete=require_complete,
        xbrl_recheck=checkpoint.get("xbrl_recheck") is True,
        m1_evidence=m1_evidence,
    )
    audit = replace(
        _audit_raw(folder, run.filings),
        pinned_sources=collection_object(checkpoint.get("sources", {})),
    )
    _check_root_financial(checkpoint, audit)
    if (
        checkpoint.get("execution_date") != day.isoformat()
        or history_start > day
        or report.get("run_scope") != "current_opendart_universe_with_bounded_source_collection"
        or collection_object(report["checkpoint"]).get("sha256") != pin
        or not _matches(
            survey,
            {
                "run_scope": "provided_universe_and_captured_reports",
                "query_type": "cash",
                "mode": "latest",
                "scope": "standalone",
                "requested_as_of": day.isoformat(),
                "target_count": len(roster),
            },
        )
        or not _matches(
            survey_universe,
            {
                "execution_date": day.isoformat(),
                "registry_sha256": universe.registry_sha256,
                "observed_from": universe.observed_from.isoformat(),
                "observed_until": universe.observed_until.isoformat(),
                "requests": universe.requests,
                "excluded_other_corps": list(universe.excluded_other_corps),
                "profile_sha256": [list(pair) for pair in universe.profile_sha256],
            },
        )
        or ("registry", universe.registry_sha256) not in audit.raw
        or audit.profiles != dict(universe.profile_sha256)
        or not _matches(report, {"api_requests": audit.api_calls, "web_requests": audit.web_calls})
    ):
        raise ValueError("cash_assembly_root_identity_mismatch")
    _verify_registry(audit, universe.registry_sha256, day, roster)

    entries = [collection_object(item) for item in collection_array(survey["companies"])]
    counts = cash_status_counts(entries)
    root_count = len(entries) - counts["not_processed"]
    selected = collection_array(report["selected_codes"])
    if (
        len(entries) != len(roster)
        or root_count > len(selected)
        or selected != [c.corp_code for c in roster[: len(selected)]]
        or not _matches(collection_object(survey["counts"]), counts)
        or any(not _matches(row, _identity(c)) for row, c in zip(entries, roster, strict=True))
        or any(row["status"] != "not_processed" for row in entries[root_count:])
    ):
        raise ValueError("cash_assembly_root_coverage_mismatch")
    processed = entries[:root_count]
    _check_xbrl_coverage(audit, processed, completed=report.get("stop_reason") is None)
    wanted = [
        checked
        for row, c in zip(processed, roster[:root_count], strict=True)
        if (checked := _checked_row(row, c, run, audit)) is not None
    ]
    workbook_rows = _checked_workbook(
        read_cash_artifact(folder, "matches.xlsx"),
        wanted,
        include_review=include_review,
        heading=expected_cash_heading(query, minimum, counts),
        review_companies=entries,
    )
    merged, workbook_rows = _apply_reviews(
        processed, roster[:root_count], run, audit, workbook_rows, reviews
    )
    return _Root(run, roster, report, survey, merged, workbook_rows, audit, processed)


@dataclass(frozen=True)
class _Slice:
    manifest: dict[str, object]
    audit: _Audit
    companies: list[dict[str, object]]
    workbook_rows: list[tuple[CashWorkbookRow, Comment]]
    last_observed: datetime
    original: list[dict[str, object]]


def _batch_review_rows(
    root: _Root, processed: list[dict[str, object]], start: int, selected_count: int
) -> list[dict[str, object]] | None:
    """Reconstruct rows omitted from the prefix but shown in each batch workbook."""
    if not root.run.query.request.include_review:
        return None
    rows = []
    for index, company in enumerate(root.roster):
        offset = index - start
        if 0 <= offset < len(processed):
            rows.append(processed[offset])
            continue
        stopped = 0 <= offset < selected_count
        rows.append(
            {
                "current_name": company.name,
                "status": "not_processed",
                "reason": "provider_stopped" if stopped else "company_limit_reached",
            }
        )
    return rows


def _load_slice(
    root: _Root, folder: Path, start: int, reviews: AgentReviews | HeldTasks | None = None
) -> _Slice:
    manifest = _object_file(folder, "slice.json")
    status = manifest.get("status")
    reason = manifest.get("stop_reason")
    end = collection_integer(manifest["requested_end"])
    next_index = collection_integer(manifest["next_index"])
    selected_count = next_index - start
    day = root.run.query.execution_date
    started_at = _observed(manifest.get("started_at"), day)
    updated_at = datetime.fromisoformat(required_text(manifest.get("updated_at")))
    companies = [collection_object(item) for item in collection_array(manifest["companies"])]
    counts = cash_status_counts(companies)
    markets = Counter(required_text(company.get("market")) for company in companies)
    if (
        not _matches(
            manifest,
            {**root.run.conditions, "schema": "market-cash-slice-v1", "start_index": start},
        )
        or status not in ("collecting_slice", "stopped_slice", "complete_slice")
        or (status == "stopped_slice" and (not isinstance(reason, str) or not reason.strip()))
        or (status != "stopped_slice" and reason is not None)
        or (status == "complete_slice" and next_index != end)
        or not 0 <= start <= next_index <= end <= len(root.roster)
        or start >= end
        or updated_at.utcoffset() is None
        or not root.run.query.executed_at <= started_at <= updated_at
        or (
            updated_at.astimezone(SEOUL).date() != day
            and reason != "cash_slice_execution_day_boundary"
        )
        or selected_count != len(companies)
        or counts["not_processed"] != 0
        or not _matches(
            manifest,
            {
                "remaining_after_index": len(root.roster) - next_index,
                "processed_count": selected_count,
            },
        )
        or not _matches(
            collection_object(manifest["counts"]), {**counts, "not_processed": end - next_index}
        )
        or not _matches(
            collection_object(manifest["processed_market_counts"]),
            {key: markets[key] for key in "YKN"},
        )
    ):
        raise ValueError("cash_assembly_slice_scope_or_prefix_mismatch")

    audit = _audit_raw(folder, root.run.filings)
    _check_xbrl_coverage(audit, companies, completed=status == "complete_slice")
    cursor = start
    observed = started_at
    verified: list[tuple[CashWorkbookRow, Comment]] = []
    merged: list[dict[str, object]] = []
    api = web = 0
    batches = collection_array(manifest["batches"])
    for number, item in enumerate(batches):
        batch = collection_object(item)
        after = collection_integer(batch["next_index"])
        selected = collection_array(batch["selected_codes"])
        batch_time = _observed(batch.get("executed_at"), day)
        batch_stop = batch.get("stop_reason")
        filename = f"batches/{cursor:06d}/matches.xlsx"
        if (
            not _matches(batch, {"start_index": cursor, "workbook_file": filename})
            or not 1 <= len(selected) <= 10
            or cursor + len(selected) > end
            or selected != [c.corp_code for c in root.roster[cursor : cursor + len(selected)]]
            or not cursor <= after <= min(next_index, cursor + len(selected))
            or not observed <= batch_time <= updated_at
            or (batch_stop is None and after != cursor + len(selected))
            or (
                batch_stop is not None
                and (
                    status != "stopped_slice" or batch_stop != reason or number != len(batches) - 1
                )
            )
        ):
            raise ValueError(WORKBOOK_MISMATCH)
        observed = batch_time
        batch_run = replace(
            root.run, query=QueryRun(root.run.query.request, observed), full_period=True
        )
        batch_companies = companies[cursor - start : after - start]
        rows = [
            checked
            for row, company in zip(batch_companies, root.roster[cursor:after], strict=True)
            if (checked := _checked_row(row, company, batch_run, audit)) is not None
        ]
        payload = read_cash_artifact(folder, filename)
        if _sha(payload) != _digest(batch.get("workbook_sha256")):
            raise ValueError("cash_assembly_workbook_hash_mismatch")
        # Each batch workbook counts the entire roster, even for a partial slice.
        batch_counts = cash_status_counts(batch_companies)
        batch_counts["not_processed"] = len(root.roster) - len(batch_companies)
        saved_rows = _checked_workbook(
            payload,
            rows,
            include_review=batch_run.query.request.include_review,
            review_companies=_batch_review_rows(root, batch_companies, cursor, len(selected)),
            heading=expected_cash_heading(batch_run.query, batch_run.minimum, batch_counts),
        )
        entries, sheet = _apply_reviews(
            batch_companies, root.roster[cursor:after], batch_run, audit, saved_rows, reviews
        )
        merged.extend(entries)
        verified.extend(sheet)
        api += collection_integer(batch["api_requests"])
        web += collection_integer(batch["web_requests"])
        cursor = after
    recorded_api = collection_integer(manifest["api_requests"])
    recorded_web = collection_integer(manifest["web_requests"])
    if (
        cursor != next_index
        or api > recorded_api
        or web > recorded_web
        or recorded_api > audit.api_calls
        or recorded_web > audit.web_calls
        or (
            status != "collecting_slice"
            and (recorded_api != audit.api_calls or recorded_web != audit.web_calls)
        )
    ):
        raise ValueError("cash_assembly_slice_request_or_coverage_mismatch")
    return _Slice(manifest, audit, merged, verified, observed, companies)


def _write_workbook(
    output: Path,
    rows: list[tuple[CashWorkbookRow, Comment]],
    root: _Root,
    counts: dict[str, int],
    entries: list[dict[str, object]],
) -> None:
    book, sheet = _new_cash_sheet("현금 조건 조회")
    summary = cash_survey_summary(counts, assembled=True)
    minimum = format_cash_minimum(root.run.minimum)
    day = root.run.query.execution_date
    _text(
        sheet,
        1,
        1,
        f"{day} 조회 | 기준 {day} | {minimum}억원 이상\n{summary}",
    )
    if not rows:
        sheet.merge_cells("A3:C3")
        _text(sheet, 3, 1, EMPTY_WORKBOOK_NOTICE)
    else:
        for index, (row, note) in enumerate(rows, 3):
            _text(sheet, index, 1, row.name)
            if row.url is not None:
                sheet.cell(index, 1).hyperlink = Hyperlink(ref=f"A{index}", target=row.url)
            value = sheet.cell(index, 2, row.amount)
            value.number_format = CASH_NUMBER_FORMAT
            value.comment = note
            _text(sheet, index, 3, row.caption)
        sheet.auto_filter.ref = f"A2:C{len(rows) + 2}"
    if root.run.query.request.include_review:
        add_cash_review_sheet(book, saved_review_rows(entries))
    _save_cash_sheet(book, sheet, output, wrap_header=True)


def _verify_visible_sheet(sheet: Worksheet) -> None:
    if (
        sheet.sheet_state != "visible"
        or sheet.sheet_format.zeroHeight
        or sheet.auto_filter.filterColumn
        or any(row.hidden or row.height == 0 for row in sheet.row_dimensions.values())
        or any(col.hidden or col.width == 0 for col in sheet.column_dimensions.values())
    ):
        raise ValueError(WORKBOOK_MISMATCH)


def _verify_final_workbook(payload: bytes, rows: list[tuple[CashWorkbookRow, Comment]]) -> None:
    """Check the staged sheet against replayed rows without accepting legacy link variants."""
    book = load_workbook(BytesIO(payload), data_only=False)
    try:
        matches = book.worksheets[0]
        expected = {index: row for index, (row, _) in enumerate(rows, 3)}
        for sheet in book.worksheets:
            _verify_visible_sheet(sheet)
            for index, cells in enumerate(sheet.iter_rows(), 1):
                row = expected.get(index) if sheet is matches else None
                for column, cell in enumerate(cells, 1):
                    url = row.url if row and column == 1 else None
                    note = row.note if row and column == 2 else None
                    link = cell.hyperlink
                    comment = cell.comment
                    if (
                        (link is None) != (url is None)
                        or (link and (link.target != url or link.location or link.display))
                        or (comment is None) != (note is None)
                        or (comment and (comment.text != note or comment.author != "Dartness"))
                    ):
                        raise ValueError(WORKBOOK_MISMATCH)
    finally:
        book.close()


class IncompleteCashEvaluation(ValueError):
    """The inputs are valid but some roster members still lack a verified decision."""

    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts
        super().__init__("cash_assembly_incomplete_decisions")


def _final_counts(
    roster: tuple[ListedCompany, ...], entries: list[dict[str, object]], match_count: int
) -> dict[str, int]:
    if len(entries) != len(roster) or any(
        not _matches(row, _identity(company)) for row, company in zip(entries, roster, strict=True)
    ):
        raise ValueError("cash_assembly_final_roster_mismatch")
    counts = cash_status_counts(entries)
    if match_count != counts["document_match"]:
        raise ValueError("cash_assembly_final_match_count_mismatch")
    return counts


def held_cell_tasks(
    root_folder: Path, root_sha256: str, history_start: date, slice_folders: tuple[Path, ...]
) -> HeldTasks:
    """Verify every saved batch, then return tasks an agent can read for held companies."""
    found = HeldTasks()
    root = _load_root(
        root_folder, root_sha256, history_start, require_complete=False, reviews=found
    )
    done = len(root.processed)
    for folder in slice_folders:
        done += len(_load_slice(root, folder, done, found).companies)
    return found


def assemble_cash_evaluation(
    root_folder: Path,
    root_sha256: str,
    history_start: date,
    slice_folders: tuple[Path, ...],
    output: Path,
    *,
    require_complete: bool = False,
    m1_evidence: bool = False,
    review_folders: tuple[Path, ...] = (),
) -> dict[str, object]:
    if output.exists() or output.is_symlink():
        raise ValueError("cash_assembly_new_output_required")
    folders = tuple(folder.resolve() for folder in slice_folders)
    if len(folders) != len(set(folders)) or root_folder.resolve() in folders:
        raise ValueError("cash_assembly_duplicate_slice_folder")
    reviews = load_agent_reviews(review_folders) if review_folders else None
    root = _load_root(
        root_folder,
        root_sha256,
        history_start,
        require_complete=require_complete,
        m1_evidence=m1_evidence,
        reviews=reviews,
    )
    entries = list(root.processed)
    original = list(root.original)
    workbook_rows = list(root.workbook_rows)
    api = root.audit.api_calls
    web = root.audit.web_calls
    latest = root.run.query.executed_at
    slices = []
    manifests: set[str] = set()
    for folder in folders:
        slice_ = _load_slice(root, folder, len(entries), reviews)
        digest = _sha(json.dumps(slice_.manifest, sort_keys=True, separators=(",", ":")).encode())
        if digest in manifests:
            raise ValueError("cash_assembly_duplicate_slice_artifact")
        manifests.add(digest)
        entries.extend(slice_.companies)
        original.extend(slice_.original)
        workbook_rows.extend(slice_.workbook_rows)
        api += slice_.audit.api_calls
        web += slice_.audit.web_calls
        latest = max(latest, slice_.last_observed)
        slices.append(
            {
                k: slice_.manifest[k]
                for k in ("status", "stop_reason", "start_index", "next_index", "requested_end")
            }
        )
    processed = len(entries)
    summary = _review_summary(reviews, original, entries) if reviews else None
    entries.extend(
        {
            **_identity(company),
            "status": "not_processed",
            "reason": "source_bundle_missing",
            "query_result": None,
        }
        for company in root.roster[processed:]
    )
    counts = _final_counts(root.roster, entries, len(workbook_rows))
    complete = counts["document_match"] + counts["document_non_match"] == len(root.roster)
    if require_complete and not complete:
        raise IncompleteCashEvaluation(counts)
    coverage = "all_decided" if complete else "partial"
    if require_complete:
        coverage = "complete_within_roster"
    result: dict[str, object] = {
        "run_scope": root.report["run_scope"],
        "intake": root.report["intake"],
        "api_requests": api,
        "web_requests": web,
        "selected_codes": [c.corp_code for c in root.roster[:processed]],
        "assembly": {
            "schema": "market-cash-assembly-v1",
            **root.run.conditions,
            "slices": slices,
            "processed_count": processed,
            "decision_coverage": coverage,
            "independent_financial_evaluation": False,
            **({"additional_evidence_verified": True} if m1_evidence else {}),
            **({"agent_reviews": summary} if summary else {}),
        },
        "survey": {
            **root.survey,
            "executed_at": latest.isoformat(),
            "max_companies": max(1, processed),
            "companies": entries,
            "counts": counts,
            "all_targets_processed": counts["not_processed"] == 0,
            "all_values_verified": complete,
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cash-assembly-", dir=output.parent) as temporary:
        staging = Path(temporary) / "result"
        staging.mkdir()
        _write_workbook(staging / "matches.xlsx", workbook_rows, root, counts, entries)
        workbook = read_cash_artifact(staging, "matches.xlsx")
        validate_saved_review_workbook(result, workbook)
        if require_complete:
            _verify_final_workbook(workbook, workbook_rows)
        report_bytes = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode()
        (staging / "report.json").write_bytes(report_bytes)
        try:
            review_bytes = render_cash_review(result, report_bytes, workbook, binding="same_output")
        except CashReviewTooLarge:
            review_bytes = None
        if review_bytes is not None:
            (staging / "cash-review.json").write_bytes(review_bytes)
        staging.rename(output)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--root-sha256", required=True)
    parser.add_argument("--history-start", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help="Publish only when every company on the pinned roster has a verified decision.",
    )
    parser.add_argument(
        "--reviews",
        type=Path,
        action="append",
        default=[],
        help="Folder of recorded two-session answers for held companies, one file per company.",
    )
    parser.add_argument("slices", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        result = assemble_cash_evaluation(
            args.root,
            args.root_sha256,
            args.history_start,
            tuple(args.slices),
            args.output,
            require_complete=args.require_complete,
            review_folders=tuple(args.reviews),
        )
    except IncompleteCashEvaluation as error:
        failure = {"reason": str(error), "decision_coverage": "partial", "counts": error.counts}
        parser.exit(1, json.dumps(failure) + "\n")
    except (ValueError, KeyError, OSError, CollectionError) as error:
        if args.require_complete:
            reason = str(error)
            if not re.fullmatch(r"[a-z][a-z_0-9]+", reason):
                reason = "cash_assembly_validation_failed"
            parser.exit(
                1, json.dumps({"reason": reason, "decision_coverage": None, "counts": None}) + "\n"
            )
        parser.exit(1, f"Cash evaluation assembly failed: {error}\n")
    print(json.dumps(collection_object(result["survey"])["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
