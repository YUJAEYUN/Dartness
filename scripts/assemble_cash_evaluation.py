"""Verify completed cash batches against one pinned roster and assemble their results offline."""

import argparse
import hashlib
import io
import json
import re
import tempfile
from collections import Counter
from collections.abc import Mapping
from copy import copy
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import cast
from urllib.parse import quote, urlsplit

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.worksheet import Worksheet

from dartness.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.cash.checkpoint import _decode, _snapshot
from dartness.cash.contract import CashBasis, CashEvidence, CashQuery, CashValue
from dartness.cash.evidence import supports_cash_highlight
from dartness.cash.extraction.document_cash import extract_document_cash, find_cash_source
from dartness.cash.verification.viewer import verify_cash_viewer
from dartness.cash.workbook import (
    _cash_evidence_note,
    _eok,
    _exact_won_note,
    _new_cash_sheet,
    _numeric_eok,
    _save_cash_sheet,
    _text,
)
from dartness.cash.workflows.survey import validate_survey_universe
from dartness.companies.universe import ListedCompany
from dartness.disclosures.bundle import collection_array, collection_integer, collection_object
from dartness.disclosures.document import read_native_metadata
from dartness.disclosures.history import HistoryResponse, _replay_pages
from dartness.disclosures.listing import ListRequest, month_windows
from dartness.disclosures.responses import read_archive
from dartness.disclosures.viewer import viewer_parameters
from dartness.query_contract import SEOUL, QueryRun, SnapshotRequest
from scripts.cash_review_output import CashReviewTooLarge, render_cash_review

_LIMIT = 32 * 1024 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")
_RECEIPT = re.compile(r"[0-9]{14}")
_TERMINAL = ("document_match", "document_non_match", "needs_review")
_OUTCOMES = (*_TERMINAL, "not_processed")
_BASES = {"standalone": "법인 자체", "separate": "법인 자체(별도)", "individual": "법인 자체(개별)"}
_HEADERS = ("법인명", "현금및현금성자산(억원)", "조회 기준")
_EMPTY_NOTICE = "확인된 조건 충족 법인이 없습니다. 처리 범위는 상단과 내부 기록을 확인하세요."
_BATCH_INPUT_ERROR = "cash_assembly_batch_or_workbook_mismatch"
_VIEWER_INPUT_ERROR = "cash_assembly_viewer_evidence_mismatch"
_LEGACY_EVIDENCE_NOTES = (
    "법인명 링크: 금액·기준일·단위를 대조한 재무상태표 구간입니다.\n",
    "표 바로가기 미확인: 법인명 링크는 공시 전체를 엽니다.\n",
)


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _string(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("cash_assembly_expected_text")
    return value


def _digest(value: object) -> str:
    digest = _string(value)
    if _DIGEST.fullmatch(digest) is None:
        raise ValueError("cash_assembly_expected_sha256")
    return digest


def _bounded_read(root: Path, name: str) -> bytes:
    path = root / name
    if path.is_symlink() or path.resolve() != root.resolve() / name or not path.is_file():
        raise ValueError("cash_assembly_required_regular_file")
    with path.open("rb") as stream:
        payload = stream.read(_LIMIT + 1)
    if len(payload) > _LIMIT:
        raise ValueError("cash_assembly_input_too_large")
    return payload


def _object_file(root: Path, name: str) -> dict[str, object]:
    return _decode(_bounded_read(root, name))


def _observed(value: object, day: date) -> datetime:
    observed = datetime.fromisoformat(_string(value))
    if observed.utcoffset() is None or observed.astimezone(SEOUL).date() != day:
        raise ValueError("cash_assembly_observation_date_mismatch")
    return observed


def _won(value: object) -> Decimal:
    try:
        amount = Decimal(_string(value))
    except InvalidOperation as error:
        raise ValueError("cash_assembly_invalid_amount") from error
    if not amount.is_finite() or abs(amount.adjusted()) > 24:
        raise ValueError("cash_assembly_invalid_amount")
    return amount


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


def _counts(rows: list[dict[str, object]]) -> dict[str, int]:
    counts = Counter(_string(row["status"]) for row in rows)
    if counts.keys() - set(_OUTCOMES):
        raise ValueError("cash_assembly_unknown_outcome")
    return {status: counts[status] for status in _OUTCOMES}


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


def _audit_raw(folder: Path) -> _Audit:
    progress = _object_file(folder, "progress.json")
    raw: dict[tuple[str, str], str] = {}
    files = set()
    profiles: dict[str, str] = {}
    listings: dict[str, list[_PageRecord]] = {}
    api_calls = web_calls = 0
    for item in collection_array(progress["requests"]):
        request = collection_object(item)
        endpoint = request.get("endpoint")
        if endpoint is None:
            web_calls += 1
            identity = _string(request.get("url"))
            pattern = r"raw/web-[0-9]{5,}\.html"
        else:
            api_calls += 1
            params = collection_object(request["parameters"])
            if endpoint == "company.json":
                if "file" in request:
                    raise ValueError("cash_assembly_company_profile_should_not_be_retained")
                if "sha256" in request:
                    profiles[_string(params.get("corp_code"))] = _digest(request["sha256"])
                continue
            if endpoint not in ("corpCode.xml", "list.json", "document.xml"):
                raise ValueError("cash_assembly_unknown_api_endpoint")
            path_endpoint = _string(endpoint)
            pattern = rf"raw/api-[0-9]{{5,}}-{re.escape(path_endpoint)}"
            if endpoint == "list.json":
                identity = _string(params.get("corp_code"))
            else:
                identity = (
                    "registry" if endpoint == "corpCode.xml" else _string(params.get("rcept_no"))
                )
                pattern += r"\.zip"
        file = request.get("file")
        if file is None:
            if "failure" not in request:
                raise ValueError("cash_assembly_raw_response_missing")
            continue
        name = _string(file)
        if re.fullmatch(pattern, name) is None or name in files:
            raise ValueError("cash_assembly_raw_path_or_duplicate")
        payload = _bounded_read(folder, name)
        digest = _digest(request.get("sha256"))
        if digest != _sha(payload) or collection_integer(request["bytes"]) != len(payload):
            raise ValueError("cash_assembly_raw_hash_or_size_mismatch")
        files.add(name)
        raw[identity, digest] = name
        if endpoint == "list.json":
            parameters = tuple((key, _string(value)) for key, value in params.items())
            listings.setdefault(identity, []).append(_PageRecord(parameters, digest, name))
    actual_files = {path.relative_to(folder).as_posix() for path in (folder / "raw").glob("*")}
    if files != actual_files:
        raise ValueError("cash_assembly_unrecorded_raw_file")
    return _Audit(folder, api_calls, web_calls, raw, profiles, listings)


@dataclass(frozen=True)
class _Run:
    conditions: dict[str, object]
    minimum: Decimal
    query: QueryRun
    history_start: date
    full_period: bool = False


@dataclass(frozen=True)
class _WorkbookRow:
    name: str
    amount: Decimal
    note_amount: Decimal
    caption: str
    url: str | None
    worker_url: str | None
    receipt: str
    cash_flow: bool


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
        if table.get("amount_highlight") is not None:
            raise ValueError(_VIEWER_INPUT_ERROR)
        table["amount_highlight"] = None
        return None, source if legacy else None
    if table.get("status") != "verified_table_section":
        raise ValueError(_VIEWER_INPUT_ERROR)

    url = _string(table.get("url"))
    section_hash = _digest(table.get("section_response_sha256"))
    if (
        urlsplit(url).path != "/report/viewer.do"
        or viewer_parameters(url).get("rcpNo") != [value.evidence.receipt_number]
        or _digest(table.get("main_response_sha256")) != main_hash
        or (url, section_hash) not in audit.raw
    ):
        raise ValueError(_VIEWER_INPUT_ERROR)

    main = _bounded_read(audit.folder, audit.raw[source, main_hash])
    section = _bounded_read(audit.folder, audit.raw[url, section_hash])
    if _sha(main) != main_hash or _sha(section) != section_hash:
        raise ValueError(_VIEWER_INPUT_ERROR)
    try:
        checked = verify_cash_viewer(value, main, lambda _: section, checked_at)
    except ValueError as error:
        if not legacy:
            raise ValueError(_VIEWER_INPUT_ERROR) from error
        # Older results can keep their financial outcome if replay cannot recover a location.
        table["amount_highlight"] = None
        return None, url
    if checked.url != url:
        raise ValueError(_VIEWER_INPUT_ERROR)
    highlight = checked.to_dict().get("amount_highlight")
    if not legacy and table["amount_highlight"] != highlight:
        raise ValueError(_VIEWER_INPUT_ERROR)
    table["amount_highlight"] = highlight
    return checked.highlight_url, url if legacy else checked.highlight_url


def _checked_row(
    entry: dict[str, object], company: ListedCompany, run: _Run, audit: _Audit
) -> _WorkbookRow | None:
    if not _matches(entry, _identity(company)):
        raise ValueError("cash_assembly_roster_company_mismatch")
    status = entry.get("status")
    if status not in _TERMINAL:
        raise ValueError("cash_assembly_processed_outcome_required")
    request, pages = _listing_scope(run, company, audit)
    if status == "needs_review":
        _string(entry.get("reason"))
        if entry.get("query_result") is not None:
            review = collection_object(entry["query_result"])
            if review.get("status") != status or review.get("selected_report") is not None:
                raise ValueError("cash_assembly_unverified_review")
        return None

    result = collection_object(entry.get("query_result"))
    report = collection_object(result.get("selected_report"))
    receipt = _string(report.get("receipt"))
    basis = _string(report.get("basis"))
    statement = report.get("source_statement", "balance_sheet")
    locator = _string(report.get("locator"))
    cash_flow = statement == "cash_flow"
    value_date = date.fromisoformat(_string(report.get("actual_as_of")))
    amount = _won(report.get("amount_krw"))
    raw_amount = AmountInput(_string(report.get("raw_amount")), _string(report.get("unit")))
    quote = normalize_krw_amount(raw_amount)
    source = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
    if (
        _RECEIPT.fullmatch(receipt) is None
        or basis not in _BASES
        or statement not in ("balance_sheet", "cash_flow")
        or cash_flow != locator.startswith("TABLE-GROUP[{XBRL}CF_")
        or _won(report.get("minimum_krw")) != run.minimum
        or (amount >= run.minimum) != (status == "document_match")
        or not isinstance(quote, NormalizedAmount)
        or quote.amount_krw != amount
        or report.get("failure") is not None
        or not run.query.earliest_date <= value_date <= run.query.anchor_date
        or not _matches(
            result,
            {
                "status": status,
                "selected_receipt": receipt,
                "latest_correction_verified": True,
                "requested_as_of": run.query.anchor_date.isoformat(),
                "earliest_date": run.query.earliest_date.isoformat(),
                "executed_at": run.query.executed_at.isoformat(),
                "basis": basis,
            },
        )
        or not _matches(
            report,
            {
                "corp_code": company.corp_code,
                "status": status,
                "currency": "KRW",
                "source_url": source,
                "request_mode": "latest",
                "requested_as_of": run.query.anchor_date.isoformat(),
                "is_prior": value_date < run.query.anchor_date,
                "checked_at": run.query.executed_at.isoformat(),
            },
        )
    ):
        raise ValueError("cash_assembly_confirmed_result_mismatch")
    listing = collection_object(result.get("history"))
    responses = collection_array(listing.get("response_sha256"))
    if (
        responses != [p.sha256 for p in pages]
        or listing.get("full_period", False) is not run.full_period
        or not _matches(
            listing,
            {
                "start": run.history_start.isoformat(),
                "end": run.query.execution_date.isoformat(),
                "corp_code": company.corp_code,
            },
        )
    ):
        raise ValueError("cash_assembly_listing_evidence_missing")
    captured = tuple(
        HistoryResponse(p.parameters, _bounded_read(audit.folder, p.file), p.sha256) for p in pages
    )
    listed = {item.receipt: item for item in _replay_pages(request, captured, None).items}
    if receipt not in listed or report.get("published_on") != listed[receipt].filed_on.isoformat():
        raise ValueError("cash_assembly_selected_receipt_outside_listing")
    selected_archive = None
    for item in collection_array(result.get("input_archives")):
        archive = collection_object(item)
        archive_receipt = _string(archive.get("receipt"))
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
    document = read_archive(_bounded_read(audit.folder, selected_archive)).get(receipt + ".xml")
    validity = collection_object(result.get("validity"))
    main_hash = _digest(validity.get("body_response_sha256"))
    if (
        document is None
        or _sha(document) != _digest(report.get("document_sha256"))
        or (source, main_hash) not in audit.raw
        or receipt not in collection_array(validity.get("family_receipts"))
    ):
        raise ValueError("cash_assembly_selected_document_or_body_mismatch")

    table = collection_object(report.get("table_link"))
    query = CashQuery(company.corp_code, value_date)
    financial_basis = cast(CashBasis, basis)
    if cash_flow:
        cover = read_native_metadata(document, periodic=True)
        section = find_cash_source(
            document, company.corp_code, financial_basis, report_code=cover.report_code
        )
        evidence = CashEvidence(source, _sha(document), section.locator, "현금흐름표", receipt)
        parsed = extract_document_cash(
            query, document, section, financial_basis, evidence, run.query.executed_at
        )
        if (
            not isinstance(parsed, CashValue)
            or parsed.source_statement != statement
            or parsed.raw_amount != raw_amount
            or parsed.amount_krw != amount
            or parsed.evidence.locator != locator
        ):
            raise ValueError("cash_assembly_confirmed_source_statement_mismatch")
        value = parsed
    else:
        value = CashValue(
            query,
            financial_basis,
            value_date,
            raw_amount,
            amount,
            CashEvidence(source, _sha(document), locator, "재무상태표", receipt),
        )
    url, worker_url = _checked_table_link(audit, table, value, main_hash, run.query.executed_at)
    if url is not None and report.get("issuer_krw_translation") is not None:
        raise ValueError(_VIEWER_INPUT_ERROR)
    report["table_link"] = table
    result["selected_report"] = report
    entry["query_result"] = result
    if status == "document_non_match":
        return None
    prior = " · 이전 자료" if value_date < run.query.anchor_date else ""
    translated = " · 공시 원화 참고표" if report.get("issuer_krw_translation") is not None else ""
    evidence_label = " · 현금흐름표 기말" if cash_flow else ""
    return _WorkbookRow(
        company.name,
        _numeric_eok(amount),
        amount,
        f"{value_date:%Y.%m.%d} · {_BASES[basis]}{prior}{translated}{evidence_label}",
        url,
        worker_url,
        receipt,
        cash_flow,
    )


def _checked_workbook(
    payload: bytes,
    wanted: list[_WorkbookRow],
    *,
    heading: str | None = None,
    coverage: tuple[str, ...] = (),
) -> list[tuple[_WorkbookRow, Comment]]:
    # Apply the same ZIP member and expanded-size safeguards used for raw disclosure input.
    read_archive(payload)
    book = load_workbook(io.BytesIO(payload), data_only=False)
    try:
        sheet = book.active
        if (
            not isinstance(sheet, Worksheet)
            or sheet.title != "현금 조건 조회"
            or tuple(sheet.cell(2, i).value for i in (1, 2, 3)) != _HEADERS
            or sheet.max_column != 3
            or sheet.max_row != max(3, len(wanted) + 2)
        ):
            raise ValueError(_BATCH_INPUT_ERROR)
        if not wanted and sheet["A3"].value != _EMPTY_NOTICE:
            raise ValueError(_BATCH_INPUT_ERROR)
        if heading is not None:
            headline, _, summary = _string(sheet["A1"].value).partition("\n")
            if headline != heading or any(item not in summary.split(" · ") for item in coverage):
                raise ValueError("cash_review_workbook_conditions_or_coverage_mismatch")
        checked = []
        for row_index, expected in enumerate(wanted, 3):
            name, value, caption = (sheet.cell(row_index, i) for i in (1, 2, 3))
            note = value.comment
            link_matches = (
                name.hyperlink is None
                if expected.worker_url is None
                else name.hyperlink is not None
                and name.hyperlink.target == expected.worker_url
                and not name.hyperlink.location
            )
            if (
                name.value != expected.name
                or name.data_type != "s"
                or not link_matches
                or type(value.value) not in (float, int)
                or Decimal(str(value.value)) != expected.amount
                or caption.value != expected.caption
                or caption.data_type != "s"
                or note is None
                or f"접수번호: {expected.receipt}" not in note.text
                or _exact_won_note(expected.note_amount, expected.cash_flow) not in note.text
            ):
                raise ValueError(_BATCH_INPUT_ERROR)
            saved_note = copy(note)
            verified_note = _cash_evidence_note(expected.url, expected.cash_flow).strip()
            if expected.worker_url != expected.url:
                for line in _LEGACY_EVIDENCE_NOTES:
                    saved_note.text = saved_note.text.replace(line, "")
                saved_note.text += "\n" + verified_note
            elif verified_note not in note.text:
                raise ValueError(_BATCH_INPUT_ERROR)
            checked.append((expected, saved_note))
        return checked
    finally:
        book.close()


def _review_workbook_urls(
    report: dict[str, object], receipt: str, amount: Decimal
) -> tuple[str | None, str | None]:
    table = collection_object(report.get("table_link"))
    if table.get("status") == "unverified":
        if table.get("amount_highlight") is not None:
            raise ValueError(_VIEWER_INPUT_ERROR)
        source = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
        return None, source if "amount_highlight" not in table else None
    if table.get("status") != "verified_table_section":
        raise ValueError(_VIEWER_INPUT_ERROR)
    url = _string(table.get("url"))
    if urlsplit(url).path != "/report/viewer.do" or viewer_parameters(url)["rcpNo"] != [receipt]:
        raise ValueError(_VIEWER_INPUT_ERROR)
    if "amount_highlight" not in table:
        return None, url  # A verified section link in the legacy workbook, with no cell evidence.
    if table["amount_highlight"] is None:
        return None, None
    highlight = collection_object(table["amount_highlight"])
    text = _string(highlight.get("text"))
    expected = f"{url}#:~:text={quote(text, safe='')}"
    shown = normalize_krw_amount(AmountInput(text, _string(highlight.get("unit"))))
    if (
        highlight.get("url") != expected
        or not supports_cash_highlight(text)
        or not isinstance(shown, NormalizedAmount)
        or shown.amount_krw != amount
    ):
        raise ValueError(_VIEWER_INPUT_ERROR)
    return expected, expected


def validate_saved_review_workbook(report: dict[str, object], workbook: bytes) -> None:
    """Check report and workbook contents before pairing saved inputs lacking a common digest."""
    survey = collection_object(report.get("survey"))
    companies = [collection_object(row) for row in collection_array(survey.get("companies"))]
    amount_minimum = _won(survey.get("minimum_krw"))
    anchor = date.fromisoformat(_string(survey.get("requested_as_of")))
    observed = datetime.fromisoformat(_string(survey.get("executed_at")))
    if observed.utcoffset() is None:
        raise ValueError("cash_review_run_time_zone_required")
    wanted = []
    for company in companies:
        if company.get("status") != "document_match":
            continue
        result = collection_object(company.get("query_result"))
        row = collection_object(result.get("selected_report"))
        receipt = _string(row.get("receipt"))
        basis = {**_BASES, "consolidated": "그룹 전체(연결)"}.get(_string(row.get("basis")))
        actual = date.fromisoformat(_string(row.get("actual_as_of")))
        amount = _won(row.get("amount_krw"))
        if (
            basis is None
            or amount < amount_minimum
            or actual > anchor
            or _RECEIPT.fullmatch(receipt) is None
            or result.get("selected_receipt") != receipt
            or row.get("corp_code") != company.get("corp_code")
            or row.get("status") != "document_match"
            or result.get("status") != "document_match"
        ):
            raise ValueError("cash_review_result_row_mismatch")
        url, workbook_url = _review_workbook_urls(row, receipt, amount)
        flow = row.get("source_statement") == "cash_flow"
        prior = " · 이전 자료" if actual < anchor else ""
        translated = " · 공시 원화 참고표" if row.get("issuer_krw_translation") is not None else ""
        statement = " · 현금흐름표 기말" if flow else ""
        wanted.append(
            _WorkbookRow(
                _string(company.get("current_name")),
                _numeric_eok(amount),
                amount,
                f"{actual:%Y.%m.%d} · {basis}{prior}{translated}{statement}",
                url,
                workbook_url,
                receipt,
                flow,
            )
        )
    minimum = format(_eok(amount_minimum), ",f")
    if "." in minimum:
        minimum = minimum.rstrip("0").rstrip(".")
    counts = _counts(companies)
    _checked_workbook(
        workbook,
        wanted,
        heading=f"{observed.astimezone(SEOUL).date()} 조회 | 기준 {anchor} | {minimum}억원 이상",
        coverage=(
            f"대상 {len(companies)}",
            f"충족 {counts['document_match']}",
            f"미충족 {counts['document_non_match']}",
            f"확인 필요 {counts['needs_review']}",
            f"미처리 {counts['not_processed']}",
        ),
    )


@dataclass(frozen=True)
class _Root:
    run: _Run
    roster: tuple[ListedCompany, ...]
    report: dict[str, object]
    survey: dict[str, object]
    processed: list[dict[str, object]]
    workbook_rows: list[tuple[_WorkbookRow, Comment]]
    audit: _Audit


def _load_root(folder: Path, pin: str, history_start: date) -> _Root:
    checkpoint_bytes = _bounded_read(folder, "checkpoint/checkpoint.json")
    if _sha(checkpoint_bytes) != _digest(pin):
        raise ValueError("cash_assembly_root_pin_mismatch")
    checkpoint = _decode(checkpoint_bytes)
    if checkpoint.get("version") != "cash-checkpoint-v1":
        raise ValueError("cash_assembly_unsupported_checkpoint")
    universe = _snapshot(checkpoint["universe"])
    roster = tuple(sorted(universe.companies, key=lambda company: company.corp_code))
    report = _object_file(folder, "report.json")
    survey = collection_object(report["survey"])
    intake = collection_object(report["intake"])
    day = universe.execution_date
    checked_at = _observed(survey.get("executed_at"), day)
    age = collection_integer(survey.get("max_age_months"))
    minimum = _won(survey.get("minimum_krw"))
    query = QueryRun(SnapshotRequest("cash", "latest", age), checked_at)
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
    audit = _audit_raw(folder)
    if (
        checkpoint.get("execution_date") != day.isoformat()
        or history_start > day
        or minimum < 0
        or report.get("run_scope") != "current_opendart_universe_with_bounded_source_collection"
        or collection_object(report["checkpoint"]).get("sha256") != pin
        or intake.get("source") != "confirmed_runtime_intake"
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

    entries = [collection_object(item) for item in collection_array(survey["companies"])]
    counts = _counts(entries)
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
    run = _Run(conditions, minimum, query, history_start)
    processed = entries[:root_count]
    wanted = [
        checked
        for row, c in zip(processed, roster[:root_count], strict=True)
        if (checked := _checked_row(row, c, run, audit)) is not None
    ]
    workbook_rows = _checked_workbook(_bounded_read(folder, "matches.xlsx"), wanted)
    return _Root(run, roster, report, survey, processed, workbook_rows, audit)


@dataclass(frozen=True)
class _Slice:
    manifest: dict[str, object]
    audit: _Audit
    companies: list[dict[str, object]]
    workbook_rows: list[tuple[_WorkbookRow, Comment]]
    last_observed: datetime


def _load_slice(root: _Root, folder: Path, start: int) -> _Slice:
    manifest = _object_file(folder, "slice.json")
    status = manifest.get("status")
    reason = manifest.get("stop_reason")
    end = collection_integer(manifest["requested_end"])
    next_index = collection_integer(manifest["next_index"])
    selected_count = next_index - start
    day = root.run.query.execution_date
    started_at = _observed(manifest.get("started_at"), day)
    updated_at = datetime.fromisoformat(_string(manifest.get("updated_at")))
    companies = [collection_object(item) for item in collection_array(manifest["companies"])]
    counts = _counts(companies)
    markets = Counter(_string(company.get("market")) for company in companies)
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

    audit = _audit_raw(folder)
    cursor = start
    observed = started_at
    verified = []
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
            raise ValueError(_BATCH_INPUT_ERROR)
        observed = batch_time
        batch_run = _Run(
            root.run.conditions,
            root.run.minimum,
            QueryRun(root.run.query.request, observed),
            root.run.history_start,
            full_period=True,
        )
        rows = [
            checked
            for row, company in zip(
                companies[cursor - start : after - start], root.roster[cursor:after], strict=True
            )
            if (checked := _checked_row(row, company, batch_run, audit)) is not None
        ]
        payload = _bounded_read(folder, filename)
        if _sha(payload) != _digest(batch.get("workbook_sha256")):
            raise ValueError("cash_assembly_workbook_hash_mismatch")
        verified.extend(_checked_workbook(payload, rows))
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
    return _Slice(manifest, audit, companies, verified, observed)


def _write_workbook(
    output: Path, rows: list[tuple[_WorkbookRow, Comment]], root: _Root, counts: dict[str, int]
) -> None:
    book, sheet = _new_cash_sheet("현금 조건 조회")
    total = len(root.roster)
    caption = "전체 대상 처리" if counts["not_processed"] == 0 else "일부 대상 처리"
    minimum = format(root.run.minimum.scaleb(-8).normalize(), ",f")
    day = root.run.query.execution_date
    _text(
        sheet,
        1,
        1,
        f"{day} 조회 | 기준 {day} | {minimum}억원 이상\n"
        f"{caption} · 대상 {total} · 충족 {counts['document_match']} · "
        f"미충족 {counts['document_non_match']} · 확인 필요 {counts['needs_review']} · "
        f"미처리 {counts['not_processed']}",
    )
    if not rows:
        sheet.merge_cells("A3:C3")
        _text(sheet, 3, 1, _EMPTY_NOTICE)
    else:
        for index, (row, note) in enumerate(rows, 3):
            _text(sheet, index, 1, row.name)
            if row.url is not None:
                sheet.cell(index, 1).hyperlink = Hyperlink(ref=f"A{index}", target=row.url)
            value = sheet.cell(index, 2, row.amount)
            value.number_format = "#,##0.00"
            value.comment = note
            _text(sheet, index, 3, row.caption)
        sheet.auto_filter.ref = f"A2:C{len(rows) + 2}"
    _save_cash_sheet(book, sheet, output, wrap_header=True)


def assemble_cash_evaluation(
    root_folder: Path,
    root_sha256: str,
    history_start: date,
    slice_folders: tuple[Path, ...],
    output: Path,
) -> dict[str, object]:
    if output.exists() or output.is_symlink():
        raise ValueError("cash_assembly_new_output_required")
    folders = tuple(folder.resolve() for folder in slice_folders)
    if len(folders) != len(set(folders)) or root_folder.resolve() in folders:
        raise ValueError("cash_assembly_duplicate_slice_folder")
    root = _load_root(root_folder, root_sha256, history_start)
    entries = list(root.processed)
    workbook_rows = list(root.workbook_rows)
    api = root.audit.api_calls
    web = root.audit.web_calls
    latest = root.run.query.executed_at
    slices = []
    manifests: set[str] = set()
    for folder in folders:
        slice_ = _load_slice(root, folder, len(entries))
        digest = _sha(json.dumps(slice_.manifest, sort_keys=True, separators=(",", ":")).encode())
        if digest in manifests:
            raise ValueError("cash_assembly_duplicate_slice_artifact")
        manifests.add(digest)
        entries.extend(slice_.companies)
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
    entries.extend(
        {
            **_identity(company),
            "status": "not_processed",
            "reason": "source_bundle_missing",
            "query_result": None,
        }
        for company in root.roster[processed:]
    )
    counts = _counts(entries)
    if len(workbook_rows) != counts["document_match"]:
        raise ValueError("cash_assembly_final_match_count_mismatch")
    result = {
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
            "independent_financial_evaluation": False,
        },
        "survey": {
            **root.survey,
            "executed_at": latest.isoformat(),
            "max_companies": max(1, processed),
            "companies": entries,
            "counts": counts,
            "all_targets_processed": counts["not_processed"] == 0,
            "all_values_verified": counts["not_processed"] == counts["needs_review"] == 0,
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cash-assembly-", dir=output.parent) as temporary:
        staging = Path(temporary) / "result"
        staging.mkdir()
        _write_workbook(staging / "matches.xlsx", workbook_rows, root, counts)
        report_bytes = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode()
        (staging / "report.json").write_bytes(report_bytes)
        try:
            review_bytes = render_cash_review(
                result, report_bytes, (staging / "matches.xlsx").read_bytes(), binding="same_output"
            )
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
    parser.add_argument("slices", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        result = assemble_cash_evaluation(
            args.root, args.root_sha256, args.history_start, tuple(args.slices), args.output
        )
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"Cash evaluation assembly failed: {error}\n")
    print(json.dumps(collection_object(result["survey"])["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
