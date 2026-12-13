"""Check saved cash workbook rows and match them to a stored report."""

import io
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, urlsplit

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.worksheet.worksheet import Worksheet

from dartness.amounts import AmountInput, NormalizedAmount, normalize_krw_amount
from dartness.cash.contract import IssuerKrwTranslation
from dartness.cash.evidence import supports_cash_highlight
from dartness.cash.workbook import (
    CASH_NUMBER_FORMAT,
    CASH_REVIEW_COLUMNS,
    CASH_REVIEW_EMPTY,
    CASH_REVIEW_TITLE,
    _cash_evidence_note,
    _eok,
    _numeric_eok,
    cash_match_note,
    cash_survey_summary,
)
from dartness.cash.workflows.survey import cash_review_row
from dartness.disclosures.bundle import collection_array, collection_object
from dartness.disclosures.responses import read_archive
from dartness.disclosures.viewer import viewer_parameters
from dartness.query_contract import SEOUL

_LIMIT = 32 * 1024 * 1024
RECEIPT_NUMBER = re.compile(r"[0-9]{14}")
TERMINAL_CASH_STATUSES = ("document_match", "document_non_match", "needs_review")
_CASH_STATUSES = (*TERMINAL_CASH_STATUSES, "not_processed")
OWN_CASH_BASIS_LABELS = {
    "standalone": "법인 자체",
    "separate": "법인 자체(별도)",
    "individual": "법인 자체(개별)",
}
_BASIS_LABELS = {**OWN_CASH_BASIS_LABELS, "consolidated": "그룹 전체(연결)"}
_HEADERS = ("법인명", "현금및현금성자산(억원)", "조회 기준")
EMPTY_WORKBOOK_NOTICE = (
    "확인된 조건 충족 법인이 없습니다. 처리 범위는 상단과 내부 기록을 확인하세요."
)
WORKBOOK_MISMATCH = "cash_assembly_batch_or_workbook_mismatch"
VIEWER_EVIDENCE_MISMATCH = "cash_assembly_viewer_evidence_mismatch"
_LEGACY_EVIDENCE_NOTES = {
    "/report/viewer.do": "법인명 링크: 금액·기준일·단위를 대조한 재무상태표 구간입니다.\n",
    "/dsaf001/main.do": "표 바로가기 미확인: 법인명 링크는 공시 전체를 엽니다.\n",
}


def required_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("cash_assembly_expected_text")
    return value


def read_cash_artifact(root: Path, name: str) -> bytes:
    path = root / name
    if path.is_symlink() or path.resolve() != root.resolve() / name or not path.is_file():
        raise ValueError("cash_assembly_required_regular_file")
    with path.open("rb") as stream:
        payload = stream.read(_LIMIT + 1)
    if len(payload) > _LIMIT:
        raise ValueError("cash_assembly_input_too_large")
    return payload


def won_amount(value: object) -> Decimal:
    try:
        amount = Decimal(required_text(value))
    except InvalidOperation as error:
        raise ValueError("cash_assembly_invalid_amount") from error
    if not amount.is_finite() or abs(amount.adjusted()) > 24:
        raise ValueError("cash_assembly_invalid_amount")
    return amount


def cash_status_counts(rows: list[dict[str, object]]) -> dict[str, int]:
    counts = Counter(required_text(row["status"]) for row in rows)
    if counts.keys() - set(_CASH_STATUSES):
        raise ValueError("cash_assembly_unknown_outcome")
    return {status: counts[status] for status in _CASH_STATUSES}


@dataclass(frozen=True)
class CashWorkbookRow:
    name: str
    amount: Decimal
    caption: str
    url: str | None
    worker_url: str | None
    note: str
    cash_flow: bool


def expected_cash_caption(
    actual: date, anchor: date, basis: str, *, translated: bool, cash_flow: bool
) -> str:
    """Build the expected column C independently of the workbook writer."""
    parts = [f"{actual:%Y.%m.%d}", basis]
    if actual < anchor:
        parts.append("이전 자료")
    if translated:
        parts.append("공시 원화 참고표")
    if cash_flow:
        parts.append("현금흐름표 기말")
    return " · ".join(parts)


def _expected_notes(row: CashWorkbookRow) -> tuple[str, ...]:
    """Recognize the two historical link messages without trusting arbitrary extra text."""
    evidence = _cash_evidence_note(row.url, row.cash_flow)
    if row.worker_url != row.url:
        legacy = _LEGACY_EVIDENCE_NOTES.get(urlsplit(row.worker_url or "").path)
        if legacy is None:
            raise ValueError(WORKBOOK_MISMATCH)
        return (row.note.replace(evidence, legacy),)
    # Earlier assembly moved the checked evidence to the last line for upgraded legacy links.
    return row.note, row.note.replace(evidence, "") + "\n" + evidence.strip()


def saved_review_rows(
    companies: list[dict[str, object]], *, legacy: bool = False
) -> tuple[tuple[str, str, str], ...]:
    rows = []
    for entry in companies:
        status = required_text(entry.get("status"))
        if status in ("needs_review", "not_processed"):
            name = required_text(entry.get("current_name"))
            detail = entry.get("reason")
            reason = required_text(detail) if detail is not None else None
            generic = legacy and reason in (
                "no_data",
                "missing_file",
                "no_periodic_sources_in_captured_history",
            )
            rows.append(cash_review_row(name, status, None if generic else reason))
    return tuple(rows)


def _check_saved_reviews(sheet: Worksheet, companies: list[dict[str, object]]) -> None:
    rows = saved_review_rows(companies)
    if (
        sheet.max_row != max(3, len(rows) + 2)
        or sheet.max_column != 3
        or sheet["A1"].value != CASH_REVIEW_TITLE
        or tuple(cell.value for cell in sheet[2]) != CASH_REVIEW_COLUMNS
        or sheet.sheet_state != "visible"
    ):
        raise ValueError(WORKBOOK_MISMATCH)
    if not rows:
        if tuple(cell.value for cell in sheet[3]) != (CASH_REVIEW_EMPTY, None, None):
            raise ValueError(WORKBOOK_MISMATCH)
        return
    # Old workbooks used a generic explanation for a small set of missing-source reasons.
    legacy = saved_review_rows(companies, legacy=True)
    for index, (current, old) in enumerate(zip(rows, legacy, strict=True), start=3):
        cells = tuple(sheet.cell(index, column) for column in (1, 2, 3))
        if (
            tuple(cell.value for cell in cells) not in (current, old)
            or any(cell.data_type != "s" or cell.hyperlink is not None for cell in cells)
            or sheet.row_dimensions[index].hidden
        ):
            raise ValueError(WORKBOOK_MISMATCH)


def check_cash_workbook(
    payload: bytes,
    wanted: list[CashWorkbookRow],
    *,
    heading: str | None = None,
    include_review: bool = False,
    review_companies: list[dict[str, object]] | None = None,
) -> list[tuple[CashWorkbookRow, Comment]]:
    # Apply the same ZIP member and expanded-size safeguards used for raw disclosure input.
    read_archive(payload)
    book = load_workbook(io.BytesIO(payload), data_only=False)
    try:
        sheet = book.active
        if (
            book.sheetnames
            != (["현금 조건 조회", "확인 내역"] if include_review else ["현금 조건 조회"])
            or not isinstance(sheet, Worksheet)
            or sheet.title != "현금 조건 조회"
            or tuple(sheet.cell(2, i).value for i in (1, 2, 3)) != _HEADERS
            or sheet.max_column != 3
            or sheet.max_row != max(3, len(wanted) + 2)
        ):
            raise ValueError(WORKBOOK_MISMATCH)
        if not wanted and sheet["A3"].value != EMPTY_WORKBOOK_NOTICE:
            raise ValueError(WORKBOOK_MISMATCH)
        if heading is not None and sheet["A1"].value != heading:
            raise ValueError("cash_review_workbook_conditions_or_coverage_mismatch")
        if include_review and review_companies is not None:
            _check_saved_reviews(book["확인 내역"], review_companies)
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
                or value.hyperlink is not None
                or caption.hyperlink is not None
                or value.number_format != CASH_NUMBER_FORMAT
                or type(value.value) not in (float, int)
                or Decimal(str(value.value)) != expected.amount
                or caption.value != expected.caption
                or caption.data_type != "s"
                or note is None
                or note.text not in _expected_notes(expected)
            ):
                raise ValueError(WORKBOOK_MISMATCH)
            checked.append((expected, Comment(expected.note, "Dartness")))
        return checked
    finally:
        book.close()


def _review_workbook_urls(
    report: dict[str, object], receipt: str, amount: Decimal
) -> tuple[str | None, str | None]:
    table = collection_object(report.get("table_link"))
    if table.get("status") == "unverified":
        if table.get("amount_highlight") is not None:
            raise ValueError(VIEWER_EVIDENCE_MISMATCH)
        source = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
        return None, source if "amount_highlight" not in table else None
    if table.get("status") != "verified_table_section":
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    url = required_text(table.get("url"))
    if urlsplit(url).path != "/report/viewer.do" or viewer_parameters(url)["rcpNo"] != [receipt]:
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    if "amount_highlight" not in table:
        return None, url  # A verified section link in the legacy workbook, with no cell evidence.
    if table["amount_highlight"] is None:
        return None, None
    highlight = collection_object(table["amount_highlight"])
    text = required_text(highlight.get("text"))
    expected = f"{url}#:~:text={quote(text, safe='')}"
    shown = normalize_krw_amount(AmountInput(text, required_text(highlight.get("unit"))))
    if (
        highlight.get("url") != expected
        or not supports_cash_highlight(text)
        or not isinstance(shown, NormalizedAmount)
        or shown.amount_krw != amount
    ):
        raise ValueError(VIEWER_EVIDENCE_MISMATCH)
    return expected, expected


def _saved_amount(row: dict[str, object], expected: Decimal) -> AmountInput:
    raw = AmountInput(required_text(row.get("raw_amount")), required_text(row.get("unit")))
    quote = normalize_krw_amount(raw)
    if not isinstance(quote, NormalizedAmount) or quote.amount_krw != expected:
        raise ValueError(WORKBOOK_MISMATCH)
    return raw


def _saved_translation(value: object, amount: Decimal) -> IssuerKrwTranslation | None:
    if value is None:
        return None
    source = collection_object(value)
    translation = IssuerKrwTranslation(
        required_text(source.get("original_amount")),
        required_text(source.get("original_locator")),
        won_amount(source.get("closing_rate_krw_per_jpy")),
        required_text(source.get("rate_period")),
        required_text(source.get("rate_source")),
        required_text(source.get("rate_locator")),
        required_text(source.get("reference_section_sha256")),
    )
    translation.confirm(amount)
    if translation.to_dict() != source:
        raise ValueError(WORKBOOK_MISMATCH)
    return translation


def requested_review_sheet(survey: dict[str, object], intake: object) -> bool:
    include = survey.get("include_review_requested", False)
    if type(include) is not bool:
        raise ValueError(WORKBOOK_MISMATCH)
    if intake is not None:
        conditions = collection_object(collection_object(intake).get("conditions"))
        if "include_review" in conditions:
            selected = collection_object(conditions["include_review"])
            if selected.get("value") is not include:
                raise ValueError(WORKBOOK_MISMATCH)
    return include


def validate_saved_review_workbook(report: dict[str, object], workbook: bytes) -> None:
    """Check report and workbook contents before pairing saved inputs lacking a common digest."""
    survey = collection_object(report.get("survey"))
    companies = [collection_object(row) for row in collection_array(survey.get("companies"))]
    amount_minimum = won_amount(survey.get("minimum_krw"))
    anchor = date.fromisoformat(required_text(survey.get("requested_as_of")))
    observed = datetime.fromisoformat(required_text(survey.get("executed_at")))
    if observed.utcoffset() is None:
        raise ValueError("cash_review_run_time_zone_required")
    wanted = []
    for company in companies:
        if company.get("status") != "document_match":
            continue
        result = collection_object(company.get("query_result"))
        row = collection_object(result.get("selected_report"))
        receipt = required_text(row.get("receipt"))
        basis = _BASIS_LABELS.get(required_text(row.get("basis")))
        actual = date.fromisoformat(required_text(row.get("actual_as_of")))
        amount = won_amount(row.get("amount_krw"))
        if (
            basis is None
            or amount < amount_minimum
            or actual > anchor
            or RECEIPT_NUMBER.fullmatch(receipt) is None
            or result.get("selected_receipt") != receipt
            or row.get("source_url") != f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
            or won_amount(row.get("minimum_krw")) != amount_minimum
            or row.get("requested_as_of") != anchor.isoformat()
            or row.get("corp_code") != company.get("corp_code")
            or row.get("status") != "document_match"
            or result.get("status") != "document_match"
        ):
            raise ValueError("cash_review_result_row_mismatch")
        url, workbook_url = _review_workbook_urls(row, receipt, amount)
        flow = row.get("source_statement") == "cash_flow"
        document = row.get("document_amount")
        note = cash_match_note(
            _saved_amount(row, amount),
            amount,
            date.fromisoformat(required_text(row.get("published_on"))),
            receipt,
            url,
            cash_flow=flow,
            locator=required_text(row.get("locator")),
            document=_saved_amount(collection_object(document), amount)
            if document is not None
            else None,
            translation=_saved_translation(row.get("issuer_krw_translation"), amount),
        )
        wanted.append(
            CashWorkbookRow(
                required_text(company.get("current_name")),
                _numeric_eok(amount),
                expected_cash_caption(
                    actual,
                    anchor,
                    basis,
                    translated=row.get("issuer_krw_translation") is not None,
                    cash_flow=flow,
                ),
                url,
                workbook_url,
                note,
                flow,
            )
        )
    minimum = format(_eok(amount_minimum), ",f")
    if "." in minimum:
        minimum = minimum.rstrip("0").rstrip(".")
    counts = cash_status_counts(companies)
    summary = cash_survey_summary(counts, assembled="assembly" in report)
    day = observed.astimezone(SEOUL).date()
    check_cash_workbook(
        workbook,
        wanted,
        include_review=requested_review_sheet(survey, report.get("intake")),
        review_companies=companies,
        heading=f"{day} 조회 | 기준 {anchor} | {minimum}억원 이상\n{summary}",
    )
