"""Describe filing tools and look up evidence in one saved main document."""

import io
import lzma
import re
import struct
import zipfile
from pathlib import Path

from dartness.disclosures.bundle import read_collection_file
from dartness.disclosures.filing_search import SearchError, search_document
from dartness.disclosures.responses import CollectionError, read_archive

_SOURCE = [
    "--archive ZIP",
    "--receipt 14_DIGITS",
    "--document-sha256 SHA256",
    "(--term TEXT | --account-code ACODE)",
]
_LISTING = ["--start YYYY-MM-DD", "--end YYYY-MM-DD", "--max-requests N|provider", "--output DIR"]


def catalog() -> list[dict[str, object]]:
    return [
        {
            "name": "catalog",
            "purpose": "이 명령에서 사용할 수 있는 공시 조사 도구를 확인합니다.",
            "inputs": [],
            "outputs": ["tools"],
            "access": "offline",
            "limitations": "각 명령의 세부 사용법은 명령 이름 뒤에 --help를 붙여 확인합니다.",
        },
        {
            "name": "list",
            "purpose": "한 법인의 제출일 범위에 해당하는 공시 목록을 저장합니다.",
            "inputs": ["--corp-code NNNNNNNN", *_LISTING],
            "outputs": ["manifest_path", "item_count", "preview", "preview_truncated"],
            "access": "OpenDART",
            "limitations": "미리보기는 최대 20건입니다. 전체 목록은 manifest의 items에 있습니다.",
        },
        {
            "name": "discover",
            "purpose": "전체 등록법인의 공시에서 제목으로 정기보고서 후보를 찾습니다.",
            "inputs": _LISTING,
            "outputs": ["manifest_path", "candidate_filing_count", "candidate_company_count"],
            "access": "OpenDART",
            "limitations": "candidate_filings에서 최신 유효본과 조건 충족은 확인하지 않습니다.",
        },
        {
            "name": "document",
            "purpose": "접수번호 하나로 원본 ZIP과 주 XML을 저장합니다.",
            "inputs": ["--receipt 14_DIGITS", "[--list-manifest PATH]", "--output DIR"],
            "outputs": [
                "manifest_path",
                "receipt",
                "source_url",
                "archive_path",
                "document_path",
                "document_sha256",
            ],
            "access": "OpenDART",
            "limitations": "목록 대조에는 list의 manifest_path나 discover의 월별 목록을 씁니다.",
        },
        {
            "name": "find",
            "purpose": "document의 archive_path에서 검색어나 표의 ACODE를 찾습니다.",
            "inputs": [*_SOURCE, "[--limit 1..50]", "[--offset N]"],
            "outputs": [
                "receipt",
                "document_sha256",
                "source_url",
                "matches",
                "unsearched",
                "truncated",
                "next_offset",
            ],
            "access": "offline",
            "limitations": (
                "주 XML만 검색합니다. unsearched에 빠진 문구 위치를 남깁니다. "
                "한글 표 항목을 공백 차이만 무시해 찾으면 spacing_ignored가 참입니다."
            ),
        },
        {
            "name": "verify",
            "purpose": "같은 원문과 검색 조건으로 find가 반환한 위치를 다시 확인합니다.",
            "inputs": [*_SOURCE, "--locator matches[i].locator"],
            "outputs": ["receipt", "document_sha256", "source_url", "match", "unsearched"],
            "access": "offline",
            "limitations": "누락과 원문 출처, 최신 정정 관계, 단위와 금액은 따로 확인합니다.",
        },
    ]


def _main_document(path: Path, receipt: str) -> bytes:
    if not re.fullmatch("[0-9]{14}", receipt):
        raise CollectionError("invalid_receipt")
    try:
        if path.is_symlink() or not path.is_file():
            raise CollectionError("invalid_archive_path")
        payload = read_collection_file(path.parent, path.name, 32 * 1024 * 1024)
        if not zipfile.is_zipfile(io.BytesIO(payload)):
            raise CollectionError("invalid_zip")
        document = read_archive(payload).get(f"{receipt}.xml")
    except (OSError, RuntimeError, ValueError, lzma.LZMAError, struct.error, zipfile.BadZipFile):
        raise CollectionError("invalid_archive") from None
    if document is None:
        raise CollectionError("requested_main_document_missing")
    return document


def search_archive(
    path: Path,
    receipt: str,
    document_sha256: str,
    *,
    term: str | None,
    account_code: str | None,
    limit: int,
    offset: int,
    locator: str | None,
) -> dict[str, object]:
    document = _main_document(path, receipt)
    try:
        result = search_document(
            document,
            receipt,
            document_sha256,
            term=term,
            account_code=account_code,
            limit=limit,
            offset=offset,
            locator=locator,
        )
    except SearchError as error:
        raise CollectionError(str(error)) from None
    return {
        "receipt": receipt,
        "document_sha256": document_sha256,
        "source_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
        **result,
    }
