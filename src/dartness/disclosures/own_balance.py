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
_MISSING = "missing_or_ambiguous_balance_group"
_LEGAL_FORM = re.compile(r"^(?:주식회사|\(주\)|㈜)|(?:주식회사|\(주\)|㈜)$")


# Only formatting and the matching caption may precede the two source tables.
_OPENING = re.compile(
    r'(?:\s|<p(?: usermark="F-GL ")?></p>|<p>\s+</p>)*(?:<p>가\. 재무상태표</p>\s*)?',
    re.IGNORECASE,
)


def _table_issuer(name: str) -> str:
    return _issuer_key(re.sub(r"^\s*회사명\s*:\s*", "", name, count=1))


def _issuer_key(name: str) -> str:
    # These are presentation variants of one legal form at the name boundary.
    return _LEGAL_FORM.sub("", " ".join(name.split()), count=1).strip()


class _OwnStatement(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.text = text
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
        self.heading: str | None = None
        self.tables: list[tuple[int, int, str | None]] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def _end_offset(self) -> int:
        end = self.text.find(">", self._offset()) + 1
        if end == 0:
            raise ValueError(_MISSING)
        return end

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID:
            return
        if len(self.stack) >= 128:
            raise ValueError(_MISSING)
        if self.stack and self.stack[-1][0] == "company-name":
            raise ValueError(_MISSING)
        if tag == "company-name":
            if tuple(name for name, _ in self.stack) != ("document",):
                raise ValueError(_MISSING)
        elif tag == "title":
            fields = dict(attrs)
            if len(fields) != len(attrs) or self.title is not None:
                raise ValueError(_MISSING)
            marker = fields.get("aassocnote")
            if marker in (_FINANCE, _OWN):
                english = "".join((fields.get("eng") or "").split()).casefold()
                if marker in self.headings or ("eng" in fields and english != _TITLES[marker][1]):
                    raise ValueError(_MISSING)
                self.title = marker, []
        elif tag == "table":
            if self.table_start is not None:
                raise ValueError(_MISSING)
            own = self.headings.get(_OWN)
            if own is not None and self.stack == own[0]:
                if len(dict(attrs)) != len(attrs):
                    raise ValueError(_MISSING)
                self.table_start = self._offset()
                self.heading = None
        elif tag == "tr" and self.table_start is not None and not self.tables:
            self.context_row = []
        elif tag in _CELLS and self.table_start is not None:
            if self.cell is not None:
                raise ValueError(_MISSING)
            if not self.tables or self.heading is None:
                self.cell = []
        self.stack.append((tag, self._offset()))

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            raise ValueError(_MISSING)
        self.stack.pop()
        if tag == "title" and self.title is not None:
            marker, parts = self.title
            if "".join("".join(parts).split()) != _TITLES[marker][0]:
                raise ValueError(_MISSING)
            self.headings[marker] = self.stack.copy(), self._end_offset()
            self.title = None
        elif tag in _CELLS and self.cell is not None:
            cell = "".join(self.cell)
            if self.heading is None:
                self.heading = "".join(cell.split())
            if not self.tables:
                self.context_row.append(cell)
            self.cell = None
        elif tag == "table" and self.table_start is not None:
            self.tables.append((self.table_start, self._end_offset(), self.heading))
            self.table_start = None

    def handle_data(self, data: str) -> None:
        if self.title is not None:
            self.title[1].append(data)
        if self.cell is not None:
            self.cell.append(data)
        if self.stack and self.stack[-1][0] == "company-name":
            self.company_name.append(data)


def find_own_balance_section(text: str) -> ReportSection:
    """Read two opening tables after the caller verifies the annual-report identity."""
    if _FINANCE not in text or _OWN not in text:
        raise ValueError(_MISSING)
    parser = _OwnStatement(text)
    parser.feed(text)
    parser.close()
    finance = parser.headings.get(_FINANCE)
    own = parser.headings.get(_OWN)
    if parser.stack or finance is None or own is None or len(parser.tables) < 2:
        raise ValueError(_MISSING)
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
        raise ValueError(_MISSING)
    first, second = parser.tables[:2]
    start, first_end, title = first
    second_start, end, _ = second
    issuer = _issuer_key("".join(parser.company_name))
    if (
        title != "재무상태표"
        or not issuer
        or len(parser.context_row) != 2
        or _table_issuer(parser.context_row[0]) != issuer
        or sum(heading == "재무상태표" for _, _, heading in parser.tables) != 1
        or _OPENING.fullmatch(text[title_end:start]) is None
        or text[first_end:second_start].strip()
    ):
        raise ValueError(_MISSING)
    section = text[start:end]
    payload = section.encode("utf-8")
    if len(payload) > 256 * 1024:
        raise ValueError("balance_group_too_large")
    line = text.count("\n", 0, start) + 1
    locator = f"III. 재무에 관한 사항 / 4. 재무제표 / 재무상태표 / line {line}"
    return ReportSection(section, locator, hashlib.sha256(payload).hexdigest(), "own_statement")
