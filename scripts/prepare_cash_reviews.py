"""Write reading packets for held companies from verified batches; never starts an agent."""

import argparse
import json
from datetime import date
from pathlib import Path

from dartness.disclosures.responses import CollectionError
from dartness.review.cash_cell_handoff import prepare_cell_handoff
from scripts.assemble_cash_evaluation import held_cell_tasks


def prepare_cash_reviews(
    root: Path, root_sha256: str, history_start: date, slices: tuple[Path, ...], output: Path
) -> dict[str, object]:
    """Create one packet per company, named by its corp code, in a new folder."""
    if output.exists() or output.is_symlink():
        raise ValueError("cash_review_packets_new_output_required")
    found = held_cell_tasks(root, root_sha256, history_start, slices)
    output.mkdir(parents=True)
    for code, task in sorted(found.tasks.items()):
        prepare_cell_handoff(task, output / code)
    return {
        "held": found.held,
        "tasks": {code: task.fingerprint for code, task in sorted(found.tasks.items())},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--root-sha256", required=True)
    parser.add_argument("--history-start", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("slices", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        result = prepare_cash_reviews(
            args.root, args.root_sha256, args.history_start, tuple(args.slices), args.output
        )
    except (ValueError, KeyError, OSError, CollectionError) as error:
        parser.exit(1, f"Cash review preparation failed: {error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
