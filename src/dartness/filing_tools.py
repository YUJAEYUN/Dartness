"""Collect DART filings and inspect saved evidence without financial interpretation."""

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import NoReturn, cast
from xml.etree import ElementTree

from dartness.disclosures.changes import record_changes
from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.collection import collect_history, parse_history_request
from dartness.disclosures.key_failover import DART_KEY_NAMES, DartKeyPool
from dartness.disclosures.local_tools import catalog, search_archive, xbrl_archive
from dartness.disclosures.market_discovery import (
    collect_market_window,
    discover_market_filings,
    parse_discovery_dates,
    read_registry_xml,
)
from dartness.disclosures.receipts import collect_receipts, ensure_no_credential
from dartness.disclosures.responses import CollectionError, check_provider_error
from dartness.disclosures.selected_filing import select_filing

_PREVIEW_ITEMS = 20
_PREVIEW_TITLE_LENGTH = 160


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse diagnostics can reproduce arbitrary argument text.
        raise CollectionError("invalid_arguments")


def _request_limit(value: str) -> int | None:
    if value == "provider":
        return None
    if not re.fullmatch(r"[0-9]+", value):
        raise argparse.ArgumentTypeError("expected a positive integer or provider")
    limit = int(value)
    if not limit:
        raise argparse.ArgumentTypeError("expected a positive integer or provider")
    return limit


def _period_date(value: str) -> date:
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return day


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="python -m dartness.filing_tools",
        description="Collect DART filings or check saved evidence. Run catalog for JSON usage.",
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="tool", required=True)
    commands.add_parser("catalog", help="describe available filing tools", allow_abbrev=False)
    changes = commands.add_parser(
        "changes", help="compare a saved list with local observations", allow_abbrev=False
    )
    changes.add_argument("--list-manifest", required=True, type=Path)
    changes.add_argument("--database", required=True, type=Path)
    listing = commands.add_parser("list", help="list filings for one company", allow_abbrev=False)
    listing.add_argument("--corp-code", required=True, help="eight-digit DART company code")
    discovery = commands.add_parser(
        "discover",
        help="find periodic filing candidates across registered companies",
        allow_abbrev=False,
    )
    discovery.add_argument(
        "--window-only",
        action="store_true",
        help="save a single calendar month's listings for a separately verified roster",
    )
    for command in (listing, discovery):
        command.add_argument("--start", required=True, help="first submission date (YYYY-MM-DD)")
        command.add_argument("--end", required=True, help="last submission date (YYYY-MM-DD)")
        command.add_argument(
            "--max-requests", required=True, type=_request_limit, metavar="N|provider"
        )
    document = commands.add_parser(
        "document", help="save one original filing by receipt", allow_abbrev=False
    )
    document.add_argument("--receipt", required=True, help="14-digit receipt number")
    document.add_argument("--list-manifest", type=Path, help="saved list containing this receipt")
    for command in (listing, discovery, document):
        command.add_argument("--output", required=True, type=Path, help="new output directory")
    find = commands.add_parser("find", help="search saved filing text or ACODE", allow_abbrev=False)
    verify = commands.add_parser(
        "verify", help="recheck a find locator in the same filing", allow_abbrev=False
    )
    for command in (find, verify):
        command.add_argument("--archive", required=True, type=Path, help="document archive_path")
        command.add_argument("--receipt", required=True, help="14-digit receipt number")
        command.add_argument("--document-sha256", required=True, help="SHA-256 of the main XML")
        query = command.add_mutually_exclusive_group(required=True)
        query.add_argument(
            "--term",
            help="visible text with ASCII word boundaries, ignoring case for ASCII "
            "and spacing for whole Hangul table labels",
        )
        query.add_argument("--account-code", help="exact case-sensitive ACODE on a table cell")
    find.add_argument("--limit", type=int, default=20, help="results per page (1-50, default 20)")
    find.add_argument("--offset", type=int, default=0, help="skip this many hits (default 0)")
    find.set_defaults(locator=None)
    verify.add_argument("--locator", required=True, help="locator returned by find")
    verify.set_defaults(limit=20, offset=0)
    xbrl = commands.add_parser(
        "xbrl", help="read monetary facts in a saved DART XBRL ZIP", allow_abbrev=False
    )
    xbrl.add_argument("--archive", required=True, type=Path, help="local XBRL ZIP")
    xbrl.add_argument("--archive-sha256", required=True, help="SHA-256 of that ZIP")
    xbrl.add_argument("--corp-code", required=True, help="eight-digit DART company code")
    xbrl.add_argument("--period-end", required=True, type=_period_date, metavar="YYYY-MM-DD")
    xbrl.add_argument(
        "--period-start",
        type=_period_date,
        metavar="YYYY-MM-DD",
        help="match this exact duration instead of an instant",
    )
    xbrl.add_argument("--basis", required=True, choices=("standalone", "consolidated"))
    xbrl.add_argument(
        "--concept",
        required=True,
        action="append",
        help="standard item such as ifrs-full_Assets or dart_OperatingIncomeLoss (repeatable)",
    )
    return parser


def _local_summary(args: argparse.Namespace) -> str:
    result: dict[str, object] = {"status": "ok", "tool": args.tool, "attempts": 0}
    if args.tool == "catalog":
        result.update(
            entrypoint="python -m dartness.filing_tools",
            access={
                "offline": "API 키와 네트워크 연결 없이 실행합니다.",
                "OpenDART": "DART_API_KEY 환경변수와 새 출력 경로가 필요합니다.",
            },
            tools=catalog(),
        )
        return json.dumps(result, ensure_ascii=False)
    keys = tuple(key for name in DART_KEY_NAMES if (key := os.environ.get(name, "").strip()))
    if args.tool == "changes":
        result.update(record_changes(args.list_manifest, args.database, keys))
    elif args.tool == "xbrl":
        result.update(
            xbrl_archive(
                args.archive,
                args.archive_sha256,
                corp_code=args.corp_code,
                period_start=args.period_start,
                period_end=args.period_end,
                basis=args.basis,
                concepts=tuple(args.concept),
            )
        )
    else:
        result.update(
            search_archive(
                args.archive,
                args.receipt,
                args.document_sha256,
                term=args.term,
                account_code=args.account_code,
                limit=args.limit,
                offset=args.offset,
                locator=args.locator,
            )
        )
    rendered = json.dumps(result, ensure_ascii=False)
    ensure_no_credential(rendered, {}, keys)
    return rendered


def _preview(row: dict[str, str]) -> dict[str, object]:
    receipt, title = row["receipt"], row["report_name"]
    return {
        "receipt": receipt,
        "title": title[:_PREVIEW_TITLE_LENGTH],
        "title_truncated": len(title) > _PREVIEW_TITLE_LENGTH,
        "filed_on": row["filed_on"],
        "source_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
    }


def _save(output: Path, manifest: str, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
    temporary = output / "manifest.json.part"
    with temporary.open("x", encoding="utf-8") as stream:
        stream.write(manifest)
    temporary.rename(output / "manifest.json")


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise CollectionError("invalid_response")
    return fields


def _save_discovery_source(output: Path, name: str, payload: bytes, keys: tuple[str, ...]) -> None:
    if name.endswith(".json"):
        data = json.loads(payload, object_pairs_hook=_unique_fields)
        rendered = json.dumps(data, ensure_ascii=False)
    else:
        rendered = ElementTree.tostring(read_registry_xml(payload), encoding="unicode")
    ensure_no_credential(rendered, {name: payload}, keys)
    path = output / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    with temporary.open("xb") as stream:
        stream.write(payload)
    temporary.rename(path)


def _validate_collection(args: argparse.Namespace) -> None:
    if args.tool == "discover":
        args.first, args.last = parse_discovery_dates(args.start, args.end)
    elif args.tool == "list":
        if not re.fullmatch(r"[0-9]{8}", args.corp_code) or not all(
            re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) for day in (args.start, args.end)
        ):
            raise CollectionError("invalid_history_request")
        args.request = parse_history_request(args.corp_code, args.start, args.end)
    else:
        if not re.fullmatch(r"[0-9]{14}", args.receipt):
            raise CollectionError("invalid_receipt")
        args.selected = (
            select_filing(args.list_manifest, args.receipt)
            if args.list_manifest is not None
            else {}
        )


def _prepare_output(output: Path, keys: tuple[str, ...]) -> None:
    try:
        resolved = output.resolve()
    except RuntimeError:
        raise CollectionError("output_error") from None
    ensure_no_credential(f"{output.absolute()}\n{resolved}", {}, keys)
    try:
        output.mkdir(parents=True)
    except FileExistsError:
        raise CollectionError("output_exists") from None


def main(argv: list[str] | None = None) -> int:
    tool = None
    attempts = 0
    try:
        args = _parser().parse_args(argv)
        tool = args.tool
        if tool in ("catalog", "find", "verify", "xbrl", "changes"):
            print(_local_summary(args))
            return 0

        _validate_collection(args)
        pool = DartKeyPool.from_environment(os.environ)
        limit = args.max_requests if tool in ("list", "discover") else None
        output: Path = args.output
        _prepare_output(output, pool.keys)

        def reserve() -> None:
            nonlocal attempts
            if limit is not None and attempts >= limit:
                raise CollectionError("listing_request_budget")
            attempts += 1

        def fetch(endpoint: str, params: dict[str, str]) -> bytes:
            payload = pool.request(endpoint, params, fetch_bytes, reserve)
            if endpoint in ("corpCode.xml", "document.xml"):
                check_provider_error(endpoint, payload)
            return payload

        result: dict[str, object] = {
            "status": "ok",
            "tool": tool,
            "manifest_path": str(output / "manifest.json"),
        }
        if tool == "discover":
            collect = collect_market_window if args.window_only else discover_market_filings
            manifest = collect(
                fetch,
                args.first,
                args.last,
                max_requests=args.max_requests,
                save=lambda name, payload: _save_discovery_source(output, name, payload, pool.keys),
            )
            files: dict[str, bytes] = {}
            result.update(cast(dict[str, int], manifest["counts"]))
        elif tool == "list":
            manifest, files = collect_history(fetch, args.request, max_requests=args.max_requests)
            items = cast(list[dict[str, str]], manifest["items"])
            result.update(
                item_count=len(items),
                preview=[_preview(row) for row in items[-_PREVIEW_ITEMS:]],
                preview_truncated=len(items) > _PREVIEW_ITEMS,
            )
        else:
            manifest, files = collect_receipts(fetch, [args.receipt], include_main_document=True)
            manifest.update(args.selected)
            report = cast(list[dict[str, str]], manifest["reports"])[0]
            directory = output / report["receipt"]
            result.update(
                receipt=report["receipt"],
                document_path=str(directory / report["main_document"]),
                document_sha256=report["main_document_sha256"],
                archive_path=str(directory / "document.zip"),
                source_url=report["dart_url"],
            )
        result["attempts"] = attempts
        manifest["api_attempt_count"] = attempts
        rendered = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        summary = json.dumps(result, ensure_ascii=False)
        ensure_no_credential(rendered + summary, files, pool.keys)
        _save(output, rendered, files)
    except (CollectionError, OSError) as error:
        reason = str(error) if isinstance(error, CollectionError) else "output_error"
        print(json.dumps({"status": "error", "tool": tool, "reason": reason, "attempts": attempts}))
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
