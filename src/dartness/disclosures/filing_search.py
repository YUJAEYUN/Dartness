"""Locate text or ACODE attributes in a saved DART document, without interpreting them."""

import hashlib
import json
import re
from collections import deque
from dataclasses import dataclass, field
from html.parser import HTMLParser

_CELLS = {"td", "te", "th", "tu"}
_TITLES = {"title", "cover-title"}
_HIDDEN = {"script", "style", "template", "noscript", "img"}
_STRUCTURE = (
    _CELLS
    | _TITLES
    | _HIDDEN
    | {
        "body",
        "document",
        "p",
        "span",
        "br",
        "image",
        "img-caption",
        "table",
        "table-group",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "col",
        "colgroup",
        "library",
        "a",
        "pgbrk",
        "correction",
        "cover",
        "section",
        "article",
        "header",
        "footer",
        "div",
        "caption",
        "main",
    }
)
_PREVIEW = 640
_LEADING_CONTEXT = 160


class SearchError(ValueError):
    """A fixed diagnostic code safe for the CLI to report."""


@dataclass
class _Cell:
    line: int
    code: str | None = None
    parts: list[str] = field(default_factory=list)


@dataclass
class _Block:
    tag: str
    line: int
    column: int
    in_thead: bool
    cells: list[_Cell] = field(default_factory=list)
    omitted_content: bool = False

    def snippet(self, text: str, focus: int = 0) -> dict[str, object]:
        start = max(0, min(focus - _LEADING_CONTEXT, len(text) - _PREVIEW))
        return {
            "line": self.line,
            "text": text[start : start + _PREVIEW].replace("\0", "…"),
            "text_truncated": self.omitted_content or len(text) > _PREVIEW,
        }


@dataclass
class _Table:
    line: int
    before: list[dict[str, object]]
    outer: _Block | None
    headers: list[dict[str, object]] = field(default_factory=list)
    headers_truncated: bool = False


class _Search(HTMLParser):
    def __init__(
        self,
        identity: bytes,
        term: str | None,
        account_code: str | None,
        page: range,
        locator: str | None,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.identity, self.code = identity, account_code
        self.pattern = (
            re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.ASCII | re.IGNORECASE)
            if term is not None
            else None
        )
        compact = "".join(term.split()) if term else ""
        self.hangul_label = compact if re.fullmatch("[가-힣]+", compact) else None
        self.page, self.locator = page, locator
        self.count = 0
        self.unsearched_count = 0
        self.unsearched_lines: list[int] = []
        self.matches: list[dict[str, object]] = []
        self.tags: list[str] = []
        self.seen_body = False
        self.block: _Block | None = None
        self.tables: list[_Table] = []
        self.titles: dict[int, dict[str, object]] = {}
        self.recent: deque[dict[str, object]] = deque(maxlen=2)

    def _visible(self) -> bool:
        return "body" in self.tags and _HIDDEN.isdisjoint(self.tags)

    def _unescaped_label(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        # Some DART prose uses angle brackets around a heading. A series of bare
        # words is not an XML attribute list. Never infer displayed text from it.
        if not self.block or self.block.tag != "p" or self.tags[-1] not in ("p", "span"):
            return False
        # HTMLParser treats the colon after a title prefix as part of the tag name.
        name = tag.removesuffix(":")
        if not self._visible() or not attrs or name in _STRUCTURE or name.startswith("section-"):
            return False
        raw = self.get_starttag_text() or ""
        return all(value is None for _, value in attrs) and bool(
            re.fullmatch(r"<(?:[A-Za-z][\w.-]*: )?[\w.() -]+>", raw) and re.search("[가-힣]", raw)
        )

    def _check_structure(self, tag: str) -> None:
        if (self.get_starttag_text() or "").find("<", 1) != -1:
            raise ValueError("nested_tag_in_attribute")
        if not self.tags and (self.seen_body or tag != "document"):
            raise ValueError("invalid_root")
        if (self.tags and tag == "document") or len(self.tags) >= 64:
            raise ValueError("invalid_structure")
        if tag == "body":
            if self.tags != ["document"] or self.seen_body:
                raise ValueError("invalid_body")
            self.seen_body = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._check_structure(tag)
        if self._unescaped_label(tag, attrs):
            self._omit_content()
            self.unsearched_count += 1
            if len(self.unsearched_lines) < 20:
                self.unsearched_lines.append(self.getpos()[0])
            return
        if tag.endswith(":"):
            raise ValueError("invalid_tag_name")
        if tag in _HIDDEN and self._visible():
            self._omit_content()
        self.tags.append(tag)
        if not self._visible():
            return
        if self.tags[-2] == "tr" and tag not in _CELLS:
            raise ValueError("invalid_row")
        if tag == "table":
            self._omit_content()
            before = [] if self.tables else list(self.recent)
            self.tables.append(_Table(self.getpos()[0], before, self.block))
            self.block = None
        else:
            self._start_block(tag, attrs)

    def _omit_content(self) -> None:
        # A hidden element or an inner table must never join two otherwise separate tokens.
        if self.block:
            self.block.omitted_content = True
            self.handle_data(" \0 ")

    def _start_block(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line, column = self.getpos()
        if tag in _CELLS:
            if not self.block or self.block.tag != "tr" or self.tags[-2] != "tr":
                raise ValueError("invalid_cell")
            data = dict(attrs)
            if len(data) != len(attrs):
                raise ValueError("duplicate_cell_attribute")
            self.block.cells.append(_Cell(line, data.get("acode")))
        elif tag == "br" or (tag in {"p", "img-caption"} and self.block and tag != self.block.tag):
            self.handle_data(" ")
        elif tag in _TITLES or tag in {"tr", "p", "img-caption"}:
            if self.block or (tag == "tr" and not self.tables):
                raise ValueError("invalid_block")
            self.block = _Block(tag, line, column, self.tags[-2] == "thead")
            if tag != "tr":
                self.block.cells.append(_Cell(line))
        elif tag.startswith("section-") or tag == "table-group":
            self.recent.clear()

    def handle_data(self, data: str) -> None:
        if not self.tags and data.strip():
            raise ValueError("outside_document")
        if self.block and self._visible():
            if self.block.cells and self.tags[-1] != "tr":
                self.block.cells[-1].parts.append(data)
            elif data.strip():
                raise ValueError("missing_cell")

    def handle_endtag(self, tag: str) -> None:
        if not self.tags or self.tags[-1] != tag:
            raise ValueError("unbalanced_document")
        if tag == "document" and not self.seen_body:
            raise ValueError("missing_body")
        if self._visible():
            if tag == "table":
                self.block = self.tables.pop().outer
            elif self.block and self.block.tag == tag:
                self._finish(self.block)
                self.block = None
            elif tag in {"p", "img-caption"}:
                self.handle_data(" ")
            if self.titles.pop(len(self.tags), None):
                self.recent.clear()
        self.tags.pop()

    def _search_block(self, block: _Block, values: list[str], text: str) -> None:
        # Keep existing cell locations when a row also contains a spaced label.
        fallback: tuple[int, int] | None = None
        start = 0
        for index, value in enumerate(values):
            if self.pattern is not None:
                if found := self.pattern.search(value):
                    self._record(block, index, text, start + found.start())
                    return
                if (
                    fallback is None
                    and block.tag == "tr"
                    and self.hangul_label is not None
                    and value.replace(" ", "") == self.hangul_label
                ):
                    fallback = index, start
            elif block.cells[index].code == self.code:
                self._record(block, index, text, start)
                return
            start += len(value) + 3
        if fallback is not None:
            index, start = fallback
            self._record(block, index, text, start, spacing_ignored=True)

    def _finish(self, block: _Block) -> None:
        values = [" ".join("".join(cell.parts).split()) for cell in block.cells]
        text = " | ".join(values)
        self._search_block(block, values, text)
        snippet = block.snippet(text)
        if block.tag in _TITLES and self.tags[-2] != "body":
            self.titles[len(self.tags) - 1] = snippet
        if block.tag == "tr" and block.in_thead:
            table = self.tables[-1]
            if len(table.headers) < 4:
                table.headers.append(snippet)
            else:
                table.headers_truncated = True
        if len(self.tables) <= 1 and any(values):
            self.recent.append(snippet)

    def _record(
        self, block: _Block, index: int, text: str, focus: int, *, spacing_ignored: bool = False
    ) -> None:
        self.count += 1
        if self.locator is None and self.count - 1 not in self.page:
            return
        position = f"{block.line}:{block.column}".encode()
        key = hashlib.sha256(self.identity + position).hexdigest()
        if self.locator is not None and key != self.locator:
            return
        result = block.snippet(text, focus)
        if spacing_ignored:
            result["spacing_ignored"] = True
        result.update(
            locator=key,
            kind=block.tag,
            column=block.column,
            end_line=self.getpos()[0],
            section=list(self.titles.values()),
        )
        if block.tag == "tr":
            table = self.tables[-1]
            result.update(
                cell=index + 1,
                cell_line=block.cells[index].line,
                table_line=table.line,
                in_thead=block.in_thead,
                before_table=table.before,
                headers=list(table.headers),
                headers_truncated=table.headers_truncated,
            )
        self.matches.append(result)


def _checked_text(document: bytes, receipt: str, document_sha256: str) -> str:
    if not re.fullmatch("[0-9]{14}", receipt):
        raise SearchError("invalid_receipt")
    if len(document) > 32 * 1024 * 1024:
        raise SearchError("document_too_large")
    if hashlib.sha256(document).hexdigest() != document_sha256:
        raise SearchError("document_hash_mismatch")
    if re.search(rb"<!DOCTYPE|<!ENTITY|<!\[|\x00", document, re.IGNORECASE):
        raise SearchError("unsafe_document_declaration")
    try:
        return document.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SearchError("unsupported_document_encoding") from None


def search_document(
    document: bytes,
    receipt: str,
    document_sha256: str,
    *,
    term: str | None,
    account_code: str | None,
    limit: int = 20,
    offset: int = 0,
    locator: str | None = None,
) -> dict[str, object]:
    """Read the entire original even on a page hit, so an incomplete tail fails verification."""
    query = term or account_code or ""
    if (term is None) == (account_code is None) or not query.strip() or "\0" in query:
        raise SearchError("invalid_search_query")
    if term is not None and len(term) > _PREVIEW - _LEADING_CONTEXT:
        raise SearchError("invalid_search_query")
    if not 1 <= limit <= 50 or offset < 0:
        raise SearchError("invalid_search_page")
    text = _checked_text(document, receipt, document_sha256)
    identity = json.dumps([receipt, document_sha256, term, account_code]).encode()
    parser = _Search(identity, term, account_code, range(offset, offset + limit), locator)
    try:
        parser.feed(text)
        parser.close()
    except (AssertionError, ValueError):
        raise SearchError("invalid_search_document") from None
    if parser.tags or not parser.seen_body:
        raise SearchError("invalid_search_document")
    unsearched = {"count": parser.unsearched_count, "first_lines": parser.unsearched_lines}
    if locator is not None:
        if len(parser.matches) != 1:
            raise SearchError("locator_mismatch")
        return {"match": parser.matches[0], "unsearched": unsearched}
    more = parser.count > offset + limit
    return {
        "matches": parser.matches,
        "unsearched": unsearched,
        "truncated": more,
        "next_offset": offset + limit if more else None,
    }
