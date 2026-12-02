"""Bounded, manually invoked OpenDART collection check; no financial extraction."""

import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from dartness.disclosures.client import (
    CollectionError as CollectionError,
)
from dartness.disclosures.client import (
    Fetch as Fetch,
)
from dartness.disclosures.client import (
    _api_status,
    _xml,
)
from dartness.disclosures.client import (
    fetch_bytes as fetch_bytes,
)
from dartness.disclosures.client import (
    read_archive as read_archive,
)

_STOCK_CODE = "084990"
_FILING_DATE = "20260320"
_REPORT_NAME = "사업보고서 (2025.12)"


def _text(row: dict[str, object], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str):
        raise CollectionError("invalid_response")
    return value


def collect(fetch: Fetch) -> tuple[dict[str, object], bytes]:
    corp_archive = read_archive(fetch("corpCode.xml", {}))
    candidates: list[tuple[str, str]] = []
    for name, payload in corp_archive.items():
        if name.lower().endswith(".xml"):
            for row in _xml(payload).findall("list"):
                if row.findtext("stock_code") == _STOCK_CODE:
                    candidates.append(
                        (row.findtext("corp_code", ""), row.findtext("corp_name", ""))
                    )
    if len(candidates) != 1:
        raise CollectionError("ambiguous_company")
    corp_code, corp_name = candidates[0]
    if not re.fullmatch(r"[0-9]{8}", corp_code) or "헬릭스미스" not in corp_name:
        raise CollectionError("company_mismatch")
    try:
        result: object = json.loads(
            fetch(
                "list.json",
                {
                    "corp_code": corp_code,
                    "bgn_de": _FILING_DATE,
                    "end_de": _FILING_DATE,
                    "pblntf_detail_ty": "A001",
                    "last_reprt_at": "N",
                    "page_count": "100",
                },
            )
        )
    except (ValueError, UnicodeError):
        raise CollectionError("invalid_json") from None
    if not isinstance(result, dict):
        raise CollectionError("invalid_response")
    _api_status(result.get("status"))
    if result.get("total_page") != 1 or not isinstance(result.get("list"), list):
        raise CollectionError("unexpected_pagination")
    reports = [
        x
        for x in result["list"]
        if isinstance(x, dict)
        and x.get("report_nm") == _REPORT_NAME
        and x.get("corp_code") == corp_code
        and x.get("rcept_dt") == _FILING_DATE
        and x.get("stock_code") == _STOCK_CODE
    ]
    if len(reports) != 1:
        raise CollectionError("ambiguous_filing")
    receipt = _text(reports[0], "rcept_no")
    if not re.fullmatch(r"[0-9]{14}", receipt):
        raise CollectionError("invalid_receipt")
    original = fetch("document.xml", {"rcept_no": receipt})
    documents = read_archive(original)
    xml_documents = {
        name: data
        for name, data in documents.items()
        if name.lower().endswith(".xml") and data.strip()
    }
    if not xml_documents:
        raise CollectionError("missing_document_xml")
    manifest: dict[str, object] = {
        "status": "collected",
        "collected_at": datetime.now(UTC).isoformat(),
        "corp_code": corp_code,
        "stock_code": _STOCK_CODE,
        "corp_name": corp_name,
        "report_name": _REPORT_NAME,
        "filing_date": _FILING_DATE,
        "rcept_no": receipt,
        "report_period_from_name": "2025.12",
        "request_count": 3,
        "dart_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
        "zip_sha256": hashlib.sha256(original).hexdigest(),
        "documents": [
            {"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in xml_documents.items()
        ],
        "financial_extraction": "not_performed",
        "correction_history": "not_checked",
    }
    return manifest, original


def main() -> int:
    key = os.environ.get("DART_API_KEY", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{40}", key):
        print("DART collection failed: missing_or_invalid_key")
        return 1
    try:
        manifest, original = collect(lambda endpoint, params: fetch_bytes(endpoint, params, key))
        rendered = json.dumps(manifest, ensure_ascii=False, indent=2)
        if key in rendered or any(key.encode() in data for data in read_archive(original).values()):
            raise CollectionError("credential_in_output")
        target = Path("work/dart-smoke")
        target.mkdir(parents=True, exist_ok=True)
        (target / "manifest.json").write_text(rendered + "\n")
        (target / "document.zip").write_bytes(original)
    except CollectionError as error:
        print(f"DART collection failed: {error}")
        return 1
    print(
        "DART collection succeeded; see the artifact manifest. Financial extraction not performed."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
