"""Find the opening balance-sheet tables in an explicitly identified own statement."""

import hashlib
import re
from html.parser import HTMLParser

from dartness.disclosures.types import ReportSection

_FINANCE = "D-0-3-0-0"
_OWN = "D-0-3-4-0"
_TITLES = {
    _FINANCE: ("III.재무에관한사항", "iii.financialmatters"),
    _OWN: ("4.재무제표", "4.separatefinancialstatements"),
}
_VOID = {"br", "col", "hr", "img", "input", "link", "meta", "wbr"}
_CELLS = {"td", "te", "th"}
MISSING_BALANCE = "missing_or_ambiguous_balance_group"
_END_TAG = re.compile(r"</([^\s>]+)\s*>")
_LEGAL_FORM = re.compile(r"^(?:주식회사|\(주\)|㈜)|(?:주식회사|\(주\)|㈜)$")


# Only empty paragraphs and a matching caption may precede the two source tables.
_STYLE = r'(?: usermark="(?:F-GL(?:11|14)? +)?(?:B *)?(?:A-C|P[0-9]+)?")?'
_CAPTION = r"(?:가\.\s*)?재\s*무\s*상\s*태\s*표"
_TITLE_TEXT = rf"(?:{_CAPTION}|<span{_STYLE}>\s*{_CAPTION}\s*</span>)"
_OPENING = re.compile(
    rf"(?:\s|<p{_STYLE}>\s*</p>)*(?:(?P<title><p{_STYLE}>\s*{_TITLE_TEXT}\s*</p>)\s*)?",
    re.IGNORECASE,
)


def own_issuer_and_unit(row: list[str]) -> tuple[str, str]:
    """Keep the issuer and the complete parenthesized unit from the final context row."""
    if len(row) == 2:
        return row[0], row[1]
    if len(row) == 1:
        issuer, space, declaration = " ".join(row[0].split()).rpartition(" (")
        if space and issuer and re.fullmatch(r"단위 *[:：] *[^()]+\)", declaration):
            return issuer, "(" + declaration
    raise ValueError(MISSING_BALANCE)


def _issuer_key(name: str) -> str:
    # These are presentation variants of one legal form at the name boundary.
    return _LEGAL_FORM.sub("", " ".join(name.split()), count=1).strip()


def same_issuer(document_name: str, table_name: str) -> bool:
    """Match only a nonempty document name and the issuer declared beside the table unit."""
    issuer = _issuer_key(document_name)
    name = re.sub(r"^\s*회사명\s*:\s*", "", table_name, count=1)
    return bool(issuer) and _issuer_key(name) == issuer


class _OwnStatement(HTMLParser):
    def __init__(self, text: str, *, allow_captions: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.text = text
        self.allow_captions = allow_captions
        # Prose such as "<영화 제목>" looks like an unknown opening tag to HTMLParser.
        self.closed = {tag.lower() for tag in _END_TAG.findall(text)} if allow_captions else None
        self.lines = [0]
        for line in text.split("\n")[:-1]:
            self.lines.append(self.lines[-1] + len(line) + 1)
        self.stack: list[tuple[str, int]] = []
        self.headings: dict[str, tuple[list[tuple[str, int]], int]] = {}
        self.title: tuple[str, list[str]] | None = None
        self.company_name: list[str] = []
        self.table_start: int | None = None
        self.cell: list[str] | None = None
        # The opening context table declares its issuer next to the unit in its last row.
        self.context_row: list[str] = []
        self.context_index = 0
        self.first_cells = 0
        self.paragraph: list[str] | None = None
        self.heading: str | None = None
        self.tables: list[tuple[int, int, str | None]] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def _end_offset(self) -> int:
        end = self.text.find(">", self._offset()) + 1
        if end == 0:
            raise ValueError(MISSING_BALANCE)
        return end

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID or (self.closed is not None and tag not in self.closed):
            return
        if len(self.stack) >= 128:
            raise ValueError(MISSING_BALANCE)
        if self.stack and self.stack[-1][0] == "company-name":
            raise ValueError(MISSING_BALANCE)
        if tag == "company-name":
            if tuple(name for name, _ in self.stack) != ("document",):
                raise ValueError(MISSING_BALANCE)
        elif tag == "title":
            fields = dict(attrs)
            if len(fields) != len(attrs) or self.title is not None:
                raise ValueError(MISSING_BALANCE)
            marker = fields.get("aassocnote")
            if marker in (_FINANCE, _OWN):
                english = "".join((fields.get("eng") or "").split()).casefold()
                if marker in self.headings or ("eng" in fields and english != _TITLES[marker][1]):
                    raise ValueError(MISSING_BALANCE)
                self.title = marker, []
        else:
            self._start_content(tag, attrs)
        self.stack.append((tag, self._offset()))

    def _start_content(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        own = self.headings.get(_OWN)
        if tag == "table":
            if self.table_start is not None:
                raise ValueError(MISSING_BALANCE)
            if own is not None and self.stack == own[0]:
                if len(dict(attrs)) != len(attrs):
                    raise ValueError(MISSING_BALANCE)
                self.table_start = self._offset()
                self.heading = None
        elif tag == "p" and self.tables and own is not None and self.stack == own[0]:
            self.paragraph = []
        elif (
            tag == "tr" and self.table_start is not None and len(self.tables) == self.context_index
        ):
            self.context_row = []
        elif tag in _CELLS and self.table_start is not None:
            if self.cell is not None:
                raise ValueError(MISSING_BALANCE)
            if len(self.tables) == self.context_index or self.heading is None:
                self.cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            raise ValueError(MISSING_BALANCE)
        self.stack.pop()
        if tag == "title" and self.title is not None:
            marker, parts = self.title
            if "".join("".join(parts).split()) != _TITLES[marker][0]:
                raise ValueError(MISSING_BALANCE)
            self.headings[marker] = self.stack.copy(), self._end_offset()
            self.title = None
        elif tag in _CELLS and self.cell is not None:
            self._record_cell("".join(self.cell))
            self.cell = None
        elif tag == "table" and self.table_start is not None:
            if not self.tables and self.heading == "재무상태표" and self.first_cells == 1:
                self.context_index = 1
            self.tables.append((self.table_start, self._end_offset(), self.heading))
            self.table_start = None
        elif tag == "p" and self.paragraph is not None:
            if not self.allow_captions and re.fullmatch(_CAPTION, "".join(self.paragraph).strip()):
                raise ValueError(MISSING_BALANCE)
            self.paragraph = None

    def _record_cell(self, text: str) -> None:
        if self.heading is None:
            self.heading = "".join(text.split())
        if len(self.tables) == self.context_index:
            self.context_row.append(text)
            if not self.tables:
                self.first_cells += 1

    def handle_data(self, data: str) -> None:
        if self.title is not None:
            self.title[1].append(data)
        if self.cell is not None:
            self.cell.append(data)
        if self.paragraph is not None:
            self.paragraph.append(data)
        if self.stack and self.stack[-1][0] == "company-name":
            self.company_name.append(data)


def _opening_bounds(parser: _OwnStatement, title_end: int) -> tuple[int, int]:
    tables, text = parser.tables, parser.text
    start, first_end, title = tables[0]
    opening = _OPENING.fullmatch(text[title_end:start])
    if opening is None or len(tables) < parser.context_index + 2:
        raise ValueError(MISSING_BALANCE)
    if title != "재무상태표":
        if not opening["title"] or not title or not title.startswith("제"):
            raise ValueError(MISSING_BALANCE)
        start = title_end + opening.start("title")
    if any(heading == "재무상태표" for _, _, heading in tables[1:]):
        raise ValueError(MISSING_BALANCE)
    if parser.context_index and text[first_end : tables[1][0]].strip():
        raise ValueError(MISSING_BALANCE)
    _, context_end, _ = tables[parser.context_index]
    amount_start, end, _ = tables[parser.context_index + 1]
    if text[context_end:amount_start].strip():
        raise ValueError(MISSING_BALANCE)
    return start, end


def _own_statement(text: str, *, allow_captions: bool = False) -> tuple[_OwnStatement, int]:
    if _FINANCE not in text or _OWN not in text:
        raise ValueError(MISSING_BALANCE)
    parser = _OwnStatement(text, allow_captions=allow_captions)
    parser.feed(text)
    parser.close()
    finance = parser.headings.get(_FINANCE)
    own = parser.headings.get(_OWN)
    if parser.stack or finance is None or own is None or len(parser.tables) < 2:
        raise ValueError(MISSING_BALANCE)
    parent, parent_end = finance
    scope, title_end = own
    if (
        tuple(tag for tag, _ in parent) != ("document", "body", "section-1")
        or scope[: len(parent)] != parent
        or tuple(tag for tag, _ in scope[len(parent) :])
        not in (
            ("section-2",),
            ("library", "section-2"),
        )
        or scope[-1][1] < parent_end
    ):
        raise ValueError(MISSING_BALANCE)
    return parser, title_end


def own_statement_tables(text: str) -> tuple[str, list[tuple[int, int, str | None]]]:
    """Locate direct tables in III.4 after the caller verifies the annual-report identity."""
    parser, _ = _own_statement(text)
    return "".join(parser.company_name), parser.tables


def own_section_tables(text: str) -> tuple[str, int, list[tuple[int, int, str | None]]]:
    """Locate III.4 for a reviewed selection, including cover pages and repeated captions.

    The relaxed caption and prose rules find a review area only. They never confirm an amount.
    """
    parser, title_end = _own_statement(text, allow_captions=True)
    return "".join(parser.company_name), title_end, parser.tables


def find_own_balance_section(text: str) -> ReportSection:
    """Read the opening balance sheet after the caller verifies the annual-report identity."""
    parser, title_end = _own_statement(text)
    start, end = _opening_bounds(parser, title_end)
    name, _ = own_issuer_and_unit(parser.context_row)
    if not same_issuer("".join(parser.company_name), name):
        raise ValueError(MISSING_BALANCE)
    section = text[start:end]
    payload = section.encode("utf-8")
    if len(payload) > 256 * 1024:
        raise ValueError("balance_group_too_large")
    line = text.count("\n", 0, start) + 1
    locator = f"III. 재무에 관한 사항 / 4. 재무제표 / 재무상태표 / line {line}"
    return ReportSection(section, locator, hashlib.sha256(payload).hexdigest(), "own_statement")
