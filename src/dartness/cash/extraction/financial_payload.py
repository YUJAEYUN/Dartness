"""Read bounded API bytes and select an explicit cash row without making requests."""

import json
from collections.abc import Mapping, Sequence

from dartness.disclosures.responses import _api_status
from dartness.disclosures.types import Disclosure
from dartness.finance.account_label import core_account_name

_ACCOUNT = "ifrs-full_CashAndCashEquivalents"


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("api_duplicate_json_field")
        result[key] = value
    return result


def require_financial_identity(
    rows: Sequence[object], expected: Mapping[str, object], fs_div: str
) -> None:
    """Validate the whole filing before interpreting any individual cash row."""
    wrong_scope = False
    for row in rows:
        if not isinstance(row, dict) or any(row.get(k) != v for k, v in expected.items()):
            raise ValueError("api_report_identity_mismatch")
        if row.get("fs_div", fs_div) != fs_div:
            wrong_scope = True
    if wrong_scope:
        raise ValueError("api_scope_mismatch")


def read_cash_row(
    payload: bytes, disclosure: Disclosure, business_year: str, report_code: str, fs_div: str
) -> tuple[int, str]:
    if len(payload) > 4 * 1024 * 1024:
        raise ValueError("api_response_too_large")
    try:
        data: object = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("api_invalid_json") from None
    if not isinstance(data, dict):
        raise ValueError("api_object_required")
    _api_status(data.get("status"))
    rows = data.get("list")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError("api_bounded_nonempty_list_required")
    expected = {
        "corp_code": disclosure.corp_code,
        "rcept_no": disclosure.receipt,
        "bsns_year": business_year,
        "reprt_code": report_code,
    }
    require_financial_identity(rows, expected, fs_div)
    selected: list[tuple[int, str]] = []
    for index, row in enumerate(rows):
        if row.get("sj_div") != "BS":
            continue
        name = row.get("account_nm")
        name_matches = isinstance(name, str) and core_account_name(name) == "현금및현금성자산"
        if row.get("account_id") != _ACCOUNT and not name_matches:
            continue
        if row.get("account_id") != _ACCOUNT or not name_matches:
            raise ValueError("api_cash_account_ambiguous")
        if row.get("currency") != "KRW":
            raise ValueError("api_explicit_krw_required")
        amount = row.get("thstrm_amount")
        if not isinstance(amount, str):
            raise ValueError("api_current_amount_text_required")
        selected.append((index, amount))
    if len(selected) != 1:
        raise ValueError("api_cash_row_missing_or_duplicate")
    return selected[0]
