"""Offline input clarification for native runtimes; never launches a query or model."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from dartness.query_intake import Scalar, answer_question, evaluate_intake, load_intake


def _answer_value(raw: str) -> Scalar:
    try:
        value: object = json.loads(raw)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("answer_value_must_be_json_scalar") from error
    if isinstance(value, str | int):
        return value
    raise ValueError("answer_value_must_be_json_scalar")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--executed-at", type=datetime.fromisoformat, required=True)
    parser.add_argument("--question-sha256")
    parser.add_argument("--field")
    parser.add_argument("--value", help="JSON scalar; strings must retain JSON quotation marks")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.suffix.lower() != ".json" or args.output.exists():
        parser.error("unused_json_output_path_required")
    answer_parts = (args.question_sha256, args.field, args.value)
    if any(p is not None for p in answer_parts) and not all(p is not None for p in answer_parts):
        parser.error("question_sha256_field_and_value_required_together")
    try:
        with args.input.open("rb") as handle:
            payload = handle.read(65537)
        if len(payload) > 65536:
            raise ValueError("intake_too_large")
        draft = load_intake(payload.decode("utf-8"))
        if args.question_sha256 is not None:
            draft = answer_question(
                draft, args.executed_at, args.question_sha256, args.field, _answer_value(args.value)
            )
        result = evaluate_intake(draft, args.executed_at)
        data = result.to_dict()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation also preserves a file appearing after argument validation.
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except (OSError, UnicodeError, ValueError) as error:
        print(f"intake failed: {type(error).__name__}: {error}")
        return 1
    print(f"intake: {result.status}; collection_executed=false; output={args.output}")
    return 0 if result.status == "conditions_complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
