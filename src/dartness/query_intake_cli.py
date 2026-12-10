"""Offline input clarification for native runtimes; never launches a query or model."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from dartness.cash.workflows.intake import prepare_intake_execution, split_intake_execution
from dartness.query_intake import Scalar, answer_question, evaluate_intake, load_intake


def _answer_value(raw: str) -> Scalar:
    try:
        value: object = json.loads(raw)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("answer_value_must_be_json_scalar") from error
    if isinstance(value, str | int):
        return value
    raise ValueError("answer_value_must_be_json_scalar")


def _read_config(path: Path, limit: int, overflow: str) -> str:
    with path.open("rb") as handle:
        payload = handle.read(limit + 1)
    if len(payload) > limit:
        raise ValueError(overflow)
    return payload.decode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path)
    inputs.add_argument("--execution-config", type=Path, help="intake/execution envelope to check")
    parser.add_argument("--history-start")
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
    if (args.execution_config is None) != (args.history_start is None):
        parser.error("execution_config_and_history_start_required_together")
    if args.execution_config is not None and args.question_sha256 is not None:
        parser.error("execution_config_cannot_apply_question_answer")
    try:
        if args.execution_config is not None:
            raw = _read_config(args.execution_config, 81920, "execution_envelope_too_large")
            intake, settings = split_intake_execution(raw)
            if intake is None:
                raise ValueError("intake_and_execution_objects_required")
            bound = prepare_intake_execution(intake, settings, args.history_start, args.executed_at)
            status = "execution_plan_checked"
            data = {
                **bound.audit(),
                "status": status,
                "collection_executed": False,
                "user_confirmation_verified": False,
            }
        else:
            draft = load_intake(_read_config(args.input, 65536, "intake_too_large"))
            if args.question_sha256 is not None:
                draft = answer_question(
                    draft,
                    args.executed_at,
                    args.question_sha256,
                    args.field,
                    _answer_value(args.value),
                )
            result = evaluate_intake(draft, args.executed_at)
            status, data = result.status, result.to_dict()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation also preserves a file appearing after argument validation.
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except (OSError, UnicodeError, ValueError) as error:
        print(f"intake failed: {type(error).__name__}: {error}")
        return 1
    print(f"intake: {status}; collection_executed=false; output={args.output}")
    return 0 if status in ("conditions_complete", "execution_plan_checked") else 2


if __name__ == "__main__":
    raise SystemExit(main())
