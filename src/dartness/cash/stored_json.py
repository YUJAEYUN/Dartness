"""The duplicate-rejecting JSON format shared by saved cash artifacts."""

import json


class CheckpointError(OSError):
    """Checkpoint failures must not become financial extraction fallbacks."""


def cash_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        raise CheckpointError("checkpoint_object_required")
    return dict(value)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data: dict[str, object] = {}
    for key, value in pairs:
        if key in data:
            raise CheckpointError("checkpoint_duplicate_key")
        data[key] = value
    return data


def decode_cash_object(payload: bytes) -> dict[str, object]:
    try:
        return cash_object(json.loads(payload, object_pairs_hook=_unique))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise CheckpointError("checkpoint_invalid_json") from error
