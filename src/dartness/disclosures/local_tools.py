"""Describe filing tools and look up evidence in saved filing or XBRL archives."""

import io
import lzma
import re
import struct
import zipfile
from datetime import date
from hashlib import sha256
from pathlib import Path

from dartness.disclosures.bundle import read_collection_file
from dartness.disclosures.filing_search import SearchError, search_document
from dartness.disclosures.responses import CollectionError, read_archive
from dartness.disclosures.types import FinancialBasis
from dartness.disclosures.xbrl import XbrlFact, read_facts

_MAX_XBRL_ITEMS = 50
_MAX_XBRL_FIELD = 512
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
            "name": "changes",
            "purpose": "저장한 공시 목록을 비교해 다시 조사할 접수번호를 찾습니다.",
            "inputs": ["--list-manifest PATH", "--database FILE"],
            "outputs": [
                "scope",
                "start",
                "end",
                "collected_at",
                "observed_count",
                "unchanged_count",
                "replayed",
                "recorded_changes",
                "changes",
            ],
            "access": "offline",
            "limitations": (
                "같은 법인 또는 같은 달 전체 공시끼리 직전 종료일을 포함해 비교합니다. "
                "다시 보이지 않는 공시의 철회 여부와 전체 명부의 금액은 별도 확인이 필요합니다."
            ),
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
        {
            "name": "xbrl",
            "purpose": "저장한 재무제표 원본 XBRL ZIP에서 지정한 표준 항목의 금액을 찾습니다.",
            "inputs": [
                "--archive ZIP",
                "--archive-sha256 SHA256",
                "--corp-code NNNNNNNN",
                "--period-end YYYY-MM-DD",
                "[--period-start YYYY-MM-DD]",
                "--basis standalone|consolidated",
                "--concept ifrs-full_NAME|dart_NAME [--concept ...]",
            ],
            "outputs": [
                "archive_sha256",
                "corp_code",
                "period_start",
                "period_end",
                "basis",
                "concepts",
                "facts",
            ],
            "access": "offline",
            "limitations": (
                "시작일이 있으면 해당 기간, 없으면 기준일의 값만 찾습니다. "
                f"요청 항목과 결과는 각각 최대 {_MAX_XBRL_ITEMS}건입니다. "
                "접수번호와 최신 정정 여부, 조건 충족 여부는 따로 확인합니다."
            ),
        },
    ]


def _archive_bytes(path: Path) -> bytes:
    try:
        if path.is_symlink() or not path.is_file():
            raise CollectionError("invalid_archive_path")
        return read_collection_file(path.parent, path.name, 32 * 1024 * 1024)
    except (OSError, RuntimeError, ValueError):
        raise CollectionError("invalid_archive") from None


def _main_document(path: Path, receipt: str) -> bytes:
    if not re.fullmatch("[0-9]{14}", receipt):
        raise CollectionError("invalid_receipt")
    payload = _archive_bytes(path)
    try:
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


def _fact_fields(fact: XbrlFact) -> dict[str, str]:
    fields = {
        "concept": fact.concept,
        "amount": format(fact.amount, "f"),
        "currency": fact.currency,
        "decimals": fact.decimals,
        "context_id": fact.context_id,
        "member": fact.member,
        "instance_sha256": fact.instance_sha256,
    }
    if any(len(value) > _MAX_XBRL_FIELD for value in fields.values()):
        raise CollectionError("xbrl_result_too_large")
    return fields


def xbrl_archive(
    path: Path,
    archive_sha256: str,
    *,
    corp_code: str,
    period_start: date | None,
    period_end: date,
    basis: FinancialBasis,
    concepts: tuple[str, ...],
) -> dict[str, object]:
    if not 1 <= len(concepts) <= _MAX_XBRL_ITEMS or any(
        len(item) > _MAX_XBRL_FIELD
        or not re.fullmatch(r"(?:ifrs-full|dart)_[A-Za-z][A-Za-z0-9_.-]*", item)
        for item in concepts
    ):
        raise CollectionError("invalid_xbrl_concepts")
    payload = _archive_bytes(path)
    digest = sha256(payload).hexdigest()
    if digest != archive_sha256.lower():
        raise CollectionError("archive_hash_mismatch")
    try:
        facts = read_facts(
            payload,
            corp_code=corp_code,
            period_start=period_start,
            period_end=period_end,
            basis=basis,
            concepts=concepts,
        )
    except (ValueError, lzma.LZMAError, struct.error, zipfile.BadZipFile):
        raise CollectionError("invalid_xbrl") from None
    if len(facts) > _MAX_XBRL_ITEMS:
        raise CollectionError("xbrl_result_too_large")
    return {
        "archive_sha256": digest,
        "corp_code": corp_code,
        "period_start": period_start.isoformat() if period_start is not None else None,
        "period_end": period_end.isoformat(),
        "basis": basis,
        "concepts": concepts,
        "facts": [_fact_fields(fact) for fact in facts],
    }
