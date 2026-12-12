"""Developer checkpoint: specified report ZIP to cash condition evidence, not final selection."""

import argparse
import json
import os
import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from dartness.cash.contract import (
    CashEvidence,
    CashNeedsReview,
    CashQuery,
    CashScope,
    CashValue,
)
from dartness.cash.result import CashReportResult, FinancialCashResult
from dartness.cash.verification.cell_review import cell_task
from dartness.cash.verification.viewer_result import attach_verified_viewer
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash.workflows.financial_api import query_cash_financial_api
from dartness.cash.workflows.report import inspect_cash_report as inspect_cash_report
from dartness.cash.workflows.report import replay_cell_review
from dartness.cash_cell_handoff import prepare_cell_handoff
from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.responses import CollectionError
from dartness.disclosures.selected_filing import read_selected_archive
from dartness.disclosures.types import Disclosure
from dartness.disclosures.viewer_client import fetch_dart_viewer
from dartness.subagent_handoff import RecordedSubagents, read_recorded_subagents


def _write_handoff_failure(output: Path) -> None:
    data = {"status": "needs_review", "failure": "filing_handoff_invalid", "amount_krw": None}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print("Specified report checkpoint: needs_review; filing handoff invalid")


def _parse_args(parser: argparse.ArgumentParser) -> argparse.Namespace:
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--archive", type=Path)
    sources.add_argument("--document-manifest", type=Path, help="saved selected filing and ZIP")
    parser.add_argument("--corp-code")
    parser.add_argument("--company-name")
    parser.add_argument("--receipt")
    parser.add_argument("--published-on", type=date.fromisoformat)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--basis", choices=["separate", "individual", "standalone", "consolidated"], required=True
    )
    parser.add_argument("--minimum-krw", type=Decimal, required=True)
    parser.add_argument("--checked-at", type=datetime.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recorded-interpretation", type=Path)
    cells = parser.add_mutually_exclusive_group()
    cells.add_argument("--recorded-cell-review", type=Path)
    cells.add_argument("--prepare-cell-review", type=Path)
    parser.add_argument("--viewer-main", type=Path)
    parser.add_argument("--viewer-section", type=Path)
    api_mode = parser.add_mutually_exclusive_group()
    api_mode.add_argument("--financial-api", action="store_true")
    api_mode.add_argument("--financial-api-json", type=Path)
    parser.add_argument("--business-year")
    parser.add_argument(
        "--report-code", choices=("11011", "11012", "11013", "11014"), default="11011"
    )
    args = parser.parse_args()
    api_enabled = args.financial_api or args.financial_api_json is not None
    if api_enabled != (args.business_year is not None):
        parser.error("financial API mode requires --business-year, and vice versa")
    cell_mode = args.recorded_cell_review is not None or args.prepare_cell_review is not None
    if cell_mode and args.report_code == "11014":
        parser.error("document cell review uses native quarter report code 11013")
    if not api_enabled and not cell_mode and args.report_code != "11011":
        parser.error("--report-code requires financial API mode")
    if args.financial_api and args.recorded_interpretation is not None:
        parser.error("recorded interpretation replay cannot make live financial API calls")
    if (args.recorded_cell_review is not None or args.prepare_cell_review is not None) and (
        api_enabled or args.recorded_interpretation is not None
    ):
        parser.error("cell review requires standalone document mode")
    if args.prepare_cell_review is not None:
        target: Path = args.prepare_cell_review
        outputs = {args.output.resolve(), args.output.with_suffix(".xlsx").resolve()}
        if (
            target.exists()
            or target.is_symlink()
            or any(
                target.resolve() == p
                or target.resolve() in p.parents
                or p in target.resolve().parents
                for p in outputs
            )
        ):
            parser.error("unused distinct cell review directory required")
    if (args.viewer_main is None) != (args.viewer_section is None):
        parser.error("--viewer-main and --viewer-section must be supplied together")
    if args.output.suffix.lower() != ".json":
        parser.error("--output must be a JSON path; XLSX is saved alongside it")
    output: Path = args.output
    if any(path.exists() or path.is_symlink() for path in (output, output.with_suffix(".xlsx"))):
        parser.error("unused JSON and XLSX output paths required")
    return args


def _read_source(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> tuple[Disclosure, bytes] | None:
    manual_fields = (args.corp_code, args.company_name, args.receipt, args.published_on)
    if args.document_manifest is not None:
        if any(value is not None for value in manual_fields):
            parser.error(
                "--document-manifest supplies the corporation, receipt and publication date"
            )
        try:
            return read_selected_archive(args.document_manifest)
        except (CollectionError, OSError, ValueError, RuntimeError):
            _write_handoff_failure(args.output)
            return None
    if any(value is None for value in manual_fields):
        parser.error("--archive requires --corp-code, --company-name, --receipt and --published-on")
    disclosure = Disclosure(
        args.receipt, args.corp_code, args.company_name, "", "", "", args.published_on, "", ""
    )
    return disclosure, args.archive.read_bytes()


def _financial_report(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
    disclosure: Disclosure,
    archive: bytes,
    scope: CashScope,
    recorded: RecordedSubagents | None,
) -> FinancialCashResult:
    saved_api: bytes | None = None
    if args.financial_api_json is not None:
        try:
            with args.financial_api_json.open("rb") as api_file:
                saved_api = api_file.read(4 * 1024 * 1024 + 1)
        except OSError:
            parser.error("financial_api_file_error")
    key = os.environ.get("DART_API_KEY", "") if args.financial_api else ""
    if args.financial_api and re.fullmatch(r"[A-Za-z0-9]{40}", key) is None:
        parser.error("valid_DART_API_KEY_required")

    def financial_fetch(endpoint: str, parameters: dict[str, str]) -> bytes:
        return saved_api if saved_api is not None else fetch_bytes(endpoint, parameters, key)

    try:
        return query_cash_financial_api(
            disclosure,
            CashQuery(disclosure.corp_code, args.as_of, scope),
            args.basis,
            args.minimum_krw,
            args.business_year,
            archive,
            args.checked_at,
            fetch=financial_fetch,
            report_code=args.report_code,
            interpreter=recorded,
        )
    except (CollectionError, ValueError) as error:
        parser.error(f"financial_api_failed: {error}")


def _verify_viewer(
    args: argparse.Namespace, result: CashReportResult, api_result: FinancialCashResult | None
) -> tuple[CashReportResult, FinancialCashResult | None]:
    viewer_main: Path | None = args.viewer_main
    viewer_section: Path | None = args.viewer_section
    verify_api_value = (
        api_result is not None
        and api_result.fallback_reason is None
        and api_result.review_reason is None
    )
    if not isinstance(result.value, CashValue) or (
        result.status != "document_match" and not verify_api_value
    ):
        return result, api_result
    offline = (
        args.recorded_interpretation is not None
        or args.recorded_cell_review is not None
        or args.prepare_cell_review is not None
        or args.financial_api_json is not None
    )
    if offline and viewer_main is None:
        result = replace(result, viewer_link_failure="offline_viewer_inputs_unavailable")
    else:
        try:
            main_page = (
                viewer_main.read_bytes()
                if viewer_main is not None
                else fetch_dart_viewer(result.disclosure.source_url)
            )

            def fetch_section(url: str) -> bytes:
                if viewer_section is not None:
                    return viewer_section.read_bytes()
                return fetch_dart_viewer(url)

            result, api_result = attach_verified_viewer(
                result, api_result, main_page, fetch_section, args.checked_at
            )
        except (ValueError, OSError) as error:
            failure = str(error) if isinstance(error, ValueError) else "viewer_file_error"
            result = replace(result, viewer_link_failure=failure)
    if (
        args.financial_api_json is not None
        and api_result is not None
        and api_result.fallback_reason is None
        and api_result.review_reason is None
        and isinstance(result.value, CashValue)
        and api_result.document_amount_check != "matched"
        and result.viewer_link is None
    ):
        # Raw API JSON has no fs_div: an unverified file cannot attest its own scope.
        reason = "saved_api_scope_not_verified"
        result = replace(result, value=None, failure=reason)
        api_result = replace(api_result, report=result, review_reason=reason)
    return result, api_result


def _audit_record(
    args: argparse.Namespace, result: CashReportResult, api_result: FinancialCashResult | None
) -> dict[str, object]:
    if api_result is None:
        data = result.to_dict()
    else:
        data = replace(api_result, report=result).to_dict()
        replay = args.financial_api_json is not None
        data["financial_api_execution"] = {
            "mode": "saved_response_replay" if replay else "official_request",
            "network_api_calls": 0 if replay else int(api_result.response_sha256 is not None),
            "saved_response_origin": "supplied_not_authenticated" if replay else None,
        }
    if args.recorded_interpretation is not None:
        data["interpretation_execution"] = {
            "mode": "recorded_response_replay",
            "attempted": result.interpretation_audit is not None,
            "model_calls": 0,
            "session_identity_origin": "supplied_not_authenticated",
            "tool_permission_isolation": "not_attested",
        }
    if args.recorded_cell_review is not None:
        data["cell_review_execution"] = {
            "mode": "recorded_response_replay",
            "model_calls": 0,
            "attempted": result.cell_review_audit is not None,
            "session_identity_origin": "supplied_not_authenticated",
            "tool_permission_isolation": "not_attested",
        }
    if args.prepare_cell_review is not None:
        task = None
        if (
            isinstance(result.value, CashNeedsReview)
            and result.value.reason == "extraction_failed"
            and result.section is not None
            and result.document_sha256 is not None
        ):
            evidence = CashEvidence(
                result.disclosure.source_url,
                result.document_sha256,
                result.section.locator,
                "Code-verified native balance group",
                result.disclosure.receipt,
            )
            task = cell_task(result.query, result.basis, evidence, result.section)
            args.prepare_cell_review.parent.mkdir(parents=True, exist_ok=True)
            prepare_cell_handoff(task, args.prepare_cell_review)
            print(f"Cell review task SHA256: {task.fingerprint}")
        data["cell_review_execution"] = {
            "mode": "prepare_only",
            "model_calls": 0,
            "task_prepared": task is not None,
            "task_sha256": task.fingerprint if task else None,
            "tool_permission_isolation": "not_attested",
        }
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    args = _parse_args(parser)
    source = _read_source(parser, args)
    if source is None:
        return 2
    disclosure, archive = source
    try:
        recorded_cells = (
            read_recorded_subagents(args.recorded_cell_review)
            if args.recorded_cell_review is not None
            else None
        )
        recorded = (
            read_recorded_subagents(args.recorded_interpretation)
            if args.recorded_interpretation is not None
            else None
        )
    except (ValueError, OSError):
        parser.error("invalid_recorded_interpretation_input")
    scope: CashScope = "consolidated" if args.basis == "consolidated" else "standalone"
    api_result = None
    if args.financial_api or args.financial_api_json is not None:
        api_result = _financial_report(parser, args, disclosure, archive, scope, recorded)
        result = api_result.report
    else:
        result = inspect_cash_report(
            disclosure,
            CashQuery(disclosure.corp_code, args.as_of, scope),
            args.basis,
            args.minimum_krw,
            archive,
            args.checked_at,
            report_code=args.report_code,
            interpreter=recorded,
            cell_reviewer=replay_cell_review(recorded_cells) if recorded_cells else None,
        )
    result, api_result = _verify_viewer(args, result, api_result)
    data = _audit_record(args, result, api_result)
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    write_cash_report_workbook(result, output.with_suffix(".xlsx"), exclusive=True)
    print(f"Specified report checkpoint: {result.status}; latest correction not verified")
    if result.status == "document_match":
        print(
            "Amount location: verified"
            if result.viewer_link and result.viewer_link.highlight_url
            else "Amount location: needs review"
        )
    return 2 if result.status == "needs_review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
