"""Export a local dashboard view from a saved cash report and checked workbook pair."""

import argparse
from pathlib import Path

from dartness.cash.stored_json import decode_cash_object
from scripts.cash_review_output import render_cash_review
from scripts.cash_workbook_verification import read_cash_artifact, validate_saved_review_workbook


def export_cash_run_review(directory: Path, output: Path) -> None:
    source = read_cash_artifact(directory, "report.json")
    report = decode_cash_object(source)
    workbook = read_cash_artifact(directory, "matches.xlsx")
    validate_saved_review_workbook(report, workbook)
    payload = render_cash_review(report, source, workbook, binding="matching_rows")
    with output.open("xb") as stream:
        stream.write(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        export_cash_run_review(args.directory, args.output)
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"Cash review export failed: {error}\n")


if __name__ == "__main__":
    main()
