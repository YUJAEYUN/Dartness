"""Discover and save checked DART listings and explicit receipt originals."""

import argparse
import json
import os
import re
from pathlib import Path
from typing import NoReturn, cast
from xml.etree import ElementTree

from dartness.disclosures.client import fetch_bytes
from dartness.disclosures.collection import collect_history, parse_history_request
from dartness.disclosures.key_failover import DartKeyPool
from dartness.disclosures.market_discovery import (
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


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="python -m dartness.filing_tools",
        description="Save official DART filing sources and print a JSON summary.",
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="tool", required=True)
    listing = commands.add_parser("list", help="list filings for one company", allow_abbrev=False)
    listing.add_argument("--corp-code", required=True, help="eight-digit DART company code")
    discovery = commands.add_parser(
        "discover",
        help="find periodic filing candidates across registered companies",
        allow_abbrev=False,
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
    return parser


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


def main(argv: list[str] | None = None) -> int:
    tool = None
    attempts = 0
    selected = None
    try:
        args = _parser().parse_args(argv)
        tool = args.tool
        if tool == "discover":
            first, last = parse_discovery_dates(args.start, args.end)
        elif tool == "list":
            if not re.fullmatch(r"[0-9]{8}", args.corp_code) or not all(
                re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) for day in (args.start, args.end)
            ):
                raise CollectionError("invalid_history_request")
            request = parse_history_request(args.corp_code, args.start, args.end)
        else:
            if not re.fullmatch(r"[0-9]{14}", args.receipt):
                raise CollectionError("invalid_receipt")
            if args.list_manifest is not None:
                selected = select_filing(args.list_manifest, args.receipt)

        pool = DartKeyPool.from_environment(os.environ)
        limit = args.max_requests if tool in ("list", "discover") else None
        output: Path = args.output
        try:
            resolved = output.resolve()
        except RuntimeError:
            raise CollectionError("output_error") from None
        ensure_no_credential(f"{output.absolute()}\n{resolved}", {}, pool.keys)
        try:
            output.mkdir(parents=True)
        except FileExistsError:
            raise CollectionError("output_exists") from None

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
            manifest = discover_market_filings(
                fetch,
                first,
                last,
                max_requests=args.max_requests,
                save=lambda name, payload: _save_discovery_source(output, name, payload, pool.keys),
            )
            files: dict[str, bytes] = {}
            result.update(cast(dict[str, int], manifest["counts"]))
        elif tool == "list":
            manifest, files = collect_history(fetch, request, max_requests=args.max_requests)
            items = cast(list[dict[str, str]], manifest["items"])
            result.update(
                item_count=len(items),
                preview=[_preview(row) for row in items[-_PREVIEW_ITEMS:]],
                preview_truncated=len(items) > _PREVIEW_ITEMS,
            )
        else:
            manifest, files = collect_receipts(fetch, [args.receipt], include_main_document=True)
            if selected is not None:
                manifest.update(selected)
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
