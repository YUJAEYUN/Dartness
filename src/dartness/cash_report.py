"""Developer checkpoint: specified report ZIP to cash condition evidence, not final selection."""

import argparse
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from dartness.cash.contract import (
    CashQuery,
    CashScope,
    CashValue,
)
from dartness.cash.report import inspect_cash_report as inspect_cash_report
from dartness.cash.viewer import fetch_dart_viewer, verify_cash_viewer
from dartness.cash.workbook import write_cash_report_workbook
from dartness.disclosures.listing import Disclosure
from dartness.subagent_handoff import read_recorded_subagents


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--corp-code", required=True)
    parser.add_argument("--company-name", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--published-on", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--basis", choices=["separate", "individual", "standalone", "consolidated"], required=True
    )
    parser.add_argument("--minimum-krw", type=Decimal, required=True)
    parser.add_argument("--checked-at", type=datetime.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recorded-interpretation", type=Path)
    parser.add_argument("--viewer-main", type=Path)
    parser.add_argument("--viewer-section", type=Path)
    args = parser.parse_args()
    if (args.viewer_main is None) != (args.viewer_section is None):
        parser.error("--viewer-main and --viewer-section must be supplied together")
    if args.output.suffix.lower() != ".json":
        parser.error("--output must be a JSON path; XLSX is saved alongside it")
    try:
        recorded = (
            read_recorded_subagents(args.recorded_interpretation)
            if args.recorded_interpretation is not None
            else None
        )
    except (ValueError, OSError):
        parser.error("invalid_recorded_interpretation_input")
    scope: CashScope = "consolidated" if args.basis == "consolidated" else "standalone"
    disclosure = Disclosure(
        args.receipt, args.corp_code, args.company_name, "", "", "", args.published_on, "", ""
    )
    result = inspect_cash_report(
        disclosure,
        CashQuery(args.corp_code, args.as_of, scope),
        args.basis,
        args.minimum_krw,
        args.archive.read_bytes(),
        args.checked_at,
        interpreter=recorded,
    )
    viewer_main: Path | None = args.viewer_main
    viewer_section: Path | None = args.viewer_section
    if result.status == "document_match" and isinstance(result.value, CashValue):
        cash_value = result.value
        if recorded is not None and viewer_main is None:
            result = replace(result, viewer_link_failure="offline_viewer_inputs_unavailable")
        else:
            try:
                main_page = (
                    viewer_main.read_bytes()
                    if viewer_main is not None
                    else fetch_dart_viewer(disclosure.source_url)
                )

                def fetch_section(url: str) -> bytes:
                    if viewer_section is not None:
                        return viewer_section.read_bytes()
                    return fetch_dart_viewer(url)

                link = verify_cash_viewer(cash_value, main_page, fetch_section, args.checked_at)
                result = replace(result, viewer_link=link)
            except (ValueError, OSError) as error:
                # Link failure never changes the cash value/condition; explicitly mark the fallback.
                failure = str(error) if isinstance(error, ValueError) else "viewer_file_error"
                result = replace(result, viewer_link_failure=failure)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    data = result.to_dict()
    if recorded is not None:
        data["interpretation_execution"] = {
            "mode": "recorded_response_replay",
            "attempted": result.interpretation_audit is not None,
            "model_calls": 0,
            "session_identity_origin": "supplied_not_authenticated",
            "tool_permission_isolation": "not_attested",
        }
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    write_cash_report_workbook(result, args.output.with_suffix(".xlsx"))
    print(f"Specified report checkpoint: {result.status}; latest correction not verified")
    if result.status == "document_match":
        print(
            "Table link: verified"
            if result.viewer_link
            else f"Table link: unverified ({result.viewer_link_failure})"
        )
    return 2 if result.status == "needs_review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
