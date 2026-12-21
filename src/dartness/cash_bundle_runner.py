"""Replay collected files; only the explicit financial API option uses keyed transport."""

import argparse
import json
import os
import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, cast

from dartness.cash.contract import CashBasis, FinancialApiConfig
from dartness.cash.workbook import write_cash_report_workbook
from dartness.cash.workflows.bundle import load_body, load_correction_pair, load_reports
from dartness.cash.workflows.latest import latest_period_rows, query_latest_cash
from dartness.cash.workflows.survey import attach_cash_table
from dartness.disclosures.bundle import load_history, read_web_file
from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.responses import CollectionError
from dartness.query.contract import QueryRun, SnapshotRequest
from dartness.subagent_handoff import read_recorded_subagents


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history-dir", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, action="append", default=[])
    parser.add_argument("--corp-code", required=True)
    parser.add_argument("--mode", choices=("latest", "as_of"), required=True)
    parser.add_argument("--max-age-months", type=int, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument(
        "--basis", choices=("separate", "individual", "standalone", "consolidated"), required=True
    )
    parser.add_argument("--minimum-krw", type=Decimal, required=True)
    parser.add_argument("--checked-at", type=datetime.fromisoformat, required=True)
    parser.add_argument(
        "--body", action="append", nargs=3, default=[], metavar=("RECEIPT", "HTML", "OBSERVED_AT")
    )
    parser.add_argument("--correction-input", type=Path, action="append", default=[])
    parser.add_argument("--table-section", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--financial-api-business-year")
    parser.add_argument("--latest-period-only", action="store_true")
    parser.add_argument("--recorded-cell-review", type=Path)
    args = parser.parse_args()
    if args.latest_period_only and args.mode != "latest":
        parser.error("--latest-period-only requires --mode latest")
    if args.recorded_cell_review is not None and (
        not args.latest_period_only or args.financial_api_business_year is not None
    ):
        parser.error("--recorded-cell-review requires --latest-period-only and no financial API")
    financial_api = None
    if args.financial_api_business_year is not None:
        key = os.environ.get("DART_API_KEY", "")
        if re.fullmatch(r"[A-Za-z0-9]{40}", key) is None:
            parser.error("valid_DART_API_KEY_required")
        try:
            financial_api = FinancialApiConfig(
                args.financial_api_business_year,
                lambda endpoint, params: fetch_bytes(endpoint, params, key),
            )
        except ValueError as error:
            parser.error(str(error))
    if args.output.suffix.lower() != ".json":
        parser.error("output must be .json")
    if args.output.exists() or args.output.with_suffix(".xlsx").exists():
        parser.error("use an unused output path; existing files are preserved")
    result = None
    try:
        run = QueryRun(
            SnapshotRequest(
                "cash", cast(Literal["latest", "as_of"], args.mode), args.max_age_months, args.as_of
            ),
            args.checked_at,
        )
        history, rows = load_history(args.history_dir, run.executed_at)
        if history.request.corp_code != args.corp_code:
            raise ValueError("history_company_mismatch")
        report_rows = (
            latest_period_rows(rows, basis=args.basis) if args.latest_period_only else rows
        )
        reports = load_reports(tuple(args.source_dir), report_rows)
        bodies = tuple(
            load_body(receipt, Path(filename), datetime.fromisoformat(observed))
            for receipt, filename, observed in args.body
        )
        pairs = tuple(load_correction_pair(path) for path in args.correction_input)
        recorded = (
            read_recorded_subagents(args.recorded_cell_review)
            if args.recorded_cell_review is not None
            else None
        )
        result = query_latest_cash(
            run,
            args.corp_code,
            cast(CashBasis, args.basis),
            args.minimum_krw,
            history,
            reports,
            bodies,
            pairs,
            financial_api=financial_api,
            latest_period_only=args.latest_period_only,
            recorded_cell_review=recorded,
        )
        if result.report is not None:
            report = result.report
            try:
                payload = (
                    read_web_file(args.table_section) if args.table_section is not None else None
                )
                result = attach_cash_table(result, bodies, payload)
            except (OSError, ValueError) as error:
                result = result.with_report(replace(report, viewer_link_failure=str(error)))
        data = result.to_dict()
    except (OSError, ValueError, CollectionError) as error:
        result = None
        data = {
            "run_scope": "collection_load_failed",
            "status": "needs_review",
            "latest_correction_verified": False,
            "selected_receipt": None,
            "reason": str(error),
        }
    requested: dict[str, object] = {
        "corp_code": args.corp_code,
        "mode": args.mode,
        "max_age_months": args.max_age_months,
        "as_of": args.as_of.isoformat() if args.as_of else None,
        "basis": args.basis,
        "minimum_krw": str(args.minimum_krw),
        "executed_at": args.checked_at.isoformat(),
    }
    if args.financial_api_business_year is not None:
        requested["financial_api_business_year"] = args.financial_api_business_year
    if args.latest_period_only:
        requested["latest_period_only"] = True
    if args.recorded_cell_review is not None:
        requested["recorded_cell_review"] = True
    data["requested"] = requested
    data["input_locations"] = {
        "history_dir": str(args.history_dir),
        "source_dirs": [str(path) for path in args.source_dir],
        "body_observations": [
            {"receipt": receipt, "file": filename, "observed_at": observed}
            for receipt, filename, observed in args.body
        ],
        "table_section_file": str(args.table_section) if args.table_section else None,
        "correction_inputs": [str(path) for path in args.correction_input],
    }
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if result is not None and result.report is not None:
            write_cash_report_workbook(
                result.report,
                args.output.with_suffix(".xlsx"),
                source_scope="captured_history_periodic_reports",
            )
    except (OSError, ValueError) as error:
        print(
            f"cash replay output failed: {type(error).__name__}; no successful file pair reported"
        )
        return 1
    print(f"cash replay: {data['status']}; output={args.output}")
    return (
        0
        if result is not None and result.report is not None and result.status != "needs_review"
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
