"""Resolve a DART table URL and cross-check its rendered cash value, without executing JS."""

import hashlib
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from html import unescape
from html.parser import HTMLParser
from typing import Literal

from dartness.cash.contract import CashBasis, CashValue
from dartness.cash.evidence import CashViewerLink as CashViewerLink
from dartness.cash.evidence import supports_cash_highlight
from dartness.cash.extraction.cash_flow import read_cash_flow_cash
from dartness.cash.extraction.table import extract_cash_table
from dartness.disclosures.viewer import decode_viewer_page, viewer_section_url


def _statement_title(basis: CashBasis, cash_flow: bool) -> str:
    if basis not in ("separate", "individual", "standalone", "consolidated"):
        raise ValueError("viewer_basis_required")
    return ("연결" if basis == "consolidated" else "") + (
        "현금흐름표" if cash_flow else "재무상태표"
    )


def cash_statement_viewer_url(
    main: bytes,
    receipt: str,
    corp_code: str,
    basis: CashBasis,
    *,
    source_statement: Literal["balance_sheet", "cash_flow"],
) -> str:
    """Find the official table for the cash source and requested financial basis."""
    if not re.fullmatch(r"[0-9]{14}", receipt) or not re.fullmatch(r"[0-9]{8}", corp_code):
        raise ValueError("viewer_identity_required")
    cash_flow = source_statement == "cash_flow"
    url = viewer_section_url(main, receipt, corp_code, _statement_title(basis, cash_flow))
    if url is None:
        raise ValueError(
            "missing_or_ambiguous_viewer_cash_flow"
            if cash_flow
            else "missing_or_ambiguous_viewer_balance_sheet"
        )
    return url


def balance_viewer_url(main: bytes, receipt: str, corp_code: str, basis: CashBasis) -> str:
    return cash_statement_viewer_url(
        main, receipt, corp_code, basis, source_statement="balance_sheet"
    )


def cash_flow_viewer_url(main: bytes, receipt: str, corp_code: str, basis: CashBasis) -> str:
    return cash_statement_viewer_url(main, receipt, corp_code, basis, source_statement="cash_flow")


class _Tables(HTMLParser):
    """Keep just complete top-level tables; page chrome is not financial input."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.tables: list[str] = []
        self.parts: list[str] | None = None
        self.heading: list[str] | None = None
        self.titles: list[str] = []
        self.page_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p" and dict(attrs).get("class") == "table-group-xbrl":
            if self.heading is not None:
                raise ValueError("nested_viewer_heading")
            self.heading = []
        if tag == "table":
            if self.parts is not None:
                raise ValueError("nested_viewer_table")
            self.parts = []
        if self.parts is not None:
            start = self.get_starttag_text()
            if start is None:
                raise ValueError("missing_viewer_start_tag")
            self.parts.append(start)

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self.heading is not None:
            self.titles.append("".join(self.heading))
            self.heading = None
        if self.parts is not None:
            self.parts.append(f"</{tag}>")
        if tag == "table":
            if self.parts is None:
                raise ValueError("unmatched_viewer_table")
            self.tables.append("".join(self.parts))
            self.parts = None

    def handle_data(self, data: str) -> None:
        self.page_text.append(data)
        if self.heading is not None:
            self.heading.append(data)
        if self.parts is not None:
            self.parts.append(data)

    def handle_entityref(self, name: str) -> None:
        self.handle_data(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.handle_data(f"&#{name};")


class FinancialApiViewerConflict(ValueError):
    def __init__(self, api_amount: Decimal, document_amount: Decimal) -> None:
        super().__init__("api_viewer_amount_mismatch")
        self.api_amount = api_amount
        self.document_amount = document_amount


def _verify_cash_viewer(
    value: CashValue,
    main: bytes,
    fetch: Callable[[str], bytes],
    checked_at: datetime,
    *,
    compare_raw: bool,
) -> CashViewerLink:
    if value.issuer_krw_translation is not None:
        raise ValueError("issuer_reference_table_link_unverified")
    receipt = value.evidence.receipt_number
    if receipt is None:
        raise ValueError("viewer_receipt_required")
    cash_flow = value.source_statement == "cash_flow"
    url = cash_statement_viewer_url(
        main, receipt, value.query.corp_code, value.basis, source_statement=value.source_statement
    )
    payload = fetch(url)
    text = decode_viewer_page(payload)
    tables = _Tables()
    tables.feed(text)
    tables.close()
    expected_title = _statement_title(value.basis, cash_flow)
    titles = ["".join(re.sub(r"^[0-9.\-\s]+", "", title).split()) for title in tables.titles]
    if titles != [expected_title] or tables.heading is not None:
        raise ValueError("viewer_section_basis_mismatch")
    if tables.parts is not None or len(tables.tables) != 2:
        raise ValueError(
            "incomplete_viewer_cash_flow" if cash_flow else "incomplete_viewer_balance_sheet"
        )
    # Reuse the existing strict period/unit/row/column checks, preserving full-source hash.
    evidence = replace(value.evidence, source_url=url)
    section = "\n".join(tables.tables)
    rendered = (
        read_cash_flow_cash(value.query, section, value.basis, evidence, checked_at, rendered=True)
        if cash_flow
        else extract_cash_table(value.query, section, value.basis, evidence, checked_at)
    )
    if (
        not compare_raw
        and isinstance(rendered, CashValue)
        and rendered.amount_krw != value.amount_krw
    ):
        raise FinancialApiViewerConflict(value.amount_krw, rendered.amount_krw)
    if not isinstance(rendered, CashValue) or (
        rendered.amount_krw != value.amount_krw
        or (compare_raw and rendered.raw_amount != value.raw_amount)
        or rendered.as_of != value.as_of
    ):
        raise ValueError("viewer_cash_value_mismatch")
    displayed = rendered.raw_amount
    # Require a single occurrence anywhere in the page before targeting just this amount.
    highlight = (
        displayed
        if supports_cash_highlight(displayed.raw_value)
        and unescape("".join(tables.page_text)).count(displayed.raw_value) == 1
        else None
    )
    return CashViewerLink(
        url, value, hashlib.sha256(main).hexdigest(), hashlib.sha256(payload).hexdigest(), highlight
    )


def verify_cash_viewer(
    value: CashValue, main: bytes, fetch: Callable[[str], bytes], checked_at: datetime
) -> CashViewerLink:
    return _verify_cash_viewer(value, main, fetch, checked_at, compare_raw=True)


def verify_financial_api_viewer(
    value: CashValue, main: bytes, fetch: Callable[[str], bytes], checked_at: datetime
) -> CashViewerLink:
    """API KRW and a displayed scaled amount must have the same exact normalized value."""
    return _verify_cash_viewer(value, main, fetch, checked_at, compare_raw=False)
