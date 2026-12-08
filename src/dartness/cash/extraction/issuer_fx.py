"""Locate an explicitly scoped issuer KRW reference and its disclosed JPY closing rate."""

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from xml.etree.ElementTree import Element, ParseError, fromstring

from dartness.cash.extraction.source_cells import source_hash, source_nodes
from dartness.disclosures.document import NativeReportMetadata, read_native_metadata
from dartness.disclosures.types import ReportSection

_SECTION_LIMIT = 256 * 1024
_BLANK = re.compile(r"\s*(?:<P>\s*</P>\s*)*")
_TABLE = re.compile(r"<TABLE(?:\s[^<>]*)?>.*?</TABLE>", re.DOTALL)
_PERIOD = re.compile(r"([0-9]{4})\.(0[1-9]|1[0-2])~([0-9]{4})\.(0[1-9]|1[0-2])")
_RATE = re.compile(r"[0-9]{1,4}\.[0-9]{1,8}")
_FINANCIAL_TITLE = re.compile(r"(?:[IVXLCDM]+|[0-9]+)\.재무에관한사항")
_NATIVE_BALANCE = re.compile(r'<TABLE-GROUP\s+ACLASS="\{XBRL\}BS_([SC])"(?:\s|>)')
_GUIDANCE = re.compile(
    r"당사의재무제표(?:등)?은엔화\(JPY\)로표시되어있으며"
    r"원화환산재무제표를작성하기위하여사용한환율의경우,"
    r"재무상태표와현금흐름표는기말환율을적용하였고,손익계산서는평균환율을적용하였습니다\."
    r"(?:한편,자본변동표중기초및기말자본은해당시점의환율을적용하였으며"
    r"자본변동은평균환율을적용하였습니다\.)?"
)
_DIRECTION = "※동환율은1엔을원화로환산한환율입니다."
_WARNING = (
    "제공되는원화표시재무정보는외화표시재무정보의참고자료로서"
    "환율적용에따라다른결과를나타낼수있으니이용시유의하시기바랍니다."
)


@dataclass(frozen=True)
class ClosingRate:
    krw_per_jpy: Decimal
    period: str
    source: str
    locator: str
    report_period_end: date


@dataclass
class _Section:
    content_start: int
    title: str = ""
    title_end: int = 0
    first_subsection: int | None = None
    end: int = 0


class _SectionHeadings(HTMLParser):
    """Verify the complete document structure and retain the native table's enclosing scopes."""

    def __init__(self, text: str, native_start: int) -> None:
        super().__init__(convert_charrefs=True)
        self.text = text
        self.native_start = native_start
        self.line_starts = [0, *(line.end() for line in re.finditer("\n", text))]
        self.parents: list[str] = []
        self.document_seen = self.body_seen = False
        self.chapter: _Section | None = None
        self.subsection: _Section | None = None
        self.active_title: tuple[_Section, list[str]] | None = None
        self.financial_chapter: _Section | None = None
        self.native_scope: tuple[_Section, _Section] | None = None

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.line_starts[line - 1] + column

    def _open_section(self, tag: str) -> None:
        start = self._offset()
        section = _Section(start + len(self.get_starttag_text() or ""))
        if tag == "section-1" and self.parents == ["document", "body"]:
            self.chapter = section
            return
        if (
            tag != "section-2"
            or self.chapter is None
            or self.parents
            not in (["document", "body", "section-1"], ["document", "body", "section-1", "library"])
        ):
            raise ValueError("issuer_fx_section_boundary")
        self.subsection = section
        if self.chapter.first_subsection is None:
            self.chapter.first_subsection = start

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.parents and tag != "document":
            raise ValueError("issuer_fx_document_boundary")
        if tag == "document":
            if self.parents or self.document_seen:
                raise ValueError("issuer_fx_document_boundary")
            self.document_seen = True
        elif tag == "body":
            if self.parents != ["document"] or self.body_seen:
                raise ValueError("issuer_fx_document_boundary")
            self.body_seen = True
        elif tag in ("section-1", "section-2"):
            self._open_section(tag)
        elif tag == "title":
            owner = self.subsection or self.chapter
            if self.active_title is not None:
                raise ValueError("issuer_fx_section_boundary")
            if (
                owner is not None
                and not owner.title
                and not self.text[owner.content_start : self._offset()].strip()
            ):
                self.active_title = (owner, [])
        elif tag == "table-group" and self._offset() == self.native_start:
            if self.parents[-1] != "section-2" or self.chapter is None or self.subsection is None:
                raise ValueError("issuer_fx_statement_scope_unverified")
            self.native_scope = (self.chapter, self.subsection)
        self.parents.append(tag)

    def handle_data(self, data: str) -> None:
        if self.active_title is not None:
            self.active_title[1].append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self.parents or self.parents.pop() != tag:
            raise ValueError("issuer_fx_section_boundary")
        if tag == "title" and self.active_title is not None:
            section, parts = self.active_title
            section.title = _compact("".join(parts))
            section.title_end = self.text.index(">", self._offset()) + 1
            self.active_title = None
        elif tag == "section-2" and self.subsection is not None:
            self.subsection.end = self._offset()
            self.subsection = None
        elif tag == "section-1" and self.chapter is not None and self.subsection is None:
            if _FINANCIAL_TITLE.fullmatch(self.chapter.title):
                if self.financial_chapter is not None:
                    raise ValueError("issuer_fx_financial_chapter_ambiguous")
                self.financial_chapter = self.chapter
            self.chapter = None
        elif tag in ("section-1", "section-2"):
            raise ValueError("issuer_fx_section_boundary")


def _compact(text: str) -> str:
    return "".join(text.split())


def _fragments(text: str) -> list[Element]:
    if len(text.encode()) > _SECTION_LIMIT or "<!" in text or "<?" in text:
        raise ValueError("issuer_fx_source_unbounded_or_unsafe")
    try:
        root = fromstring(f"<FRAGMENT>{text}</FRAGMENT>")
    except ParseError as error:
        raise ValueError("issuer_fx_incomplete_source") from error
    if (root.text or "").strip() or any((item.tail or "").strip() for item in root):
        raise ValueError("issuer_fx_incomplete_source")
    return [item for item in root if item.tag != "P" or _content(item) or len(item)]


def _content(element: Element) -> str:
    return "".join(element.itertext()).strip()


def _attached_rate_source(quote: Element, warning: Element) -> str:
    paragraphs = quote.findall("TBODY/TR/TD/P")
    warning_lines = [_compact(_content(p)) for p in warning.findall("TBODY/TR/TD/P")]
    if (
        len(paragraphs) != 2
        or _compact(_content(paragraphs[0])) != _DIRECTION
        or _compact(_content(quote)) != "".join(_compact(_content(p)) for p in paragraphs)
        or warning_lines != ["원화기준정보이용시유의사항", _WARNING]
        or _compact(_content(warning)) != "".join(warning_lines)
    ):
        raise ValueError("issuer_fx_direction_or_reference_missing")
    source = re.fullmatch(r"\(출처\s*[:：]\s*([^()\n]+?)\s*\)", _content(paragraphs[1]))
    if source is None or not source[1].strip() or len(source[1]) > 100:
        raise ValueError("issuer_fx_source_missing")
    return source[1]


def _closing_rate_source(opening: str) -> str:
    fragments = _fragments(opening)
    if [item.tag for item in fragments] != ["P", "TABLE", "TABLE", "TABLE"]:
        raise ValueError("issuer_fx_qualified_opening_required")
    guidance, rates, quote, warning = fragments
    if not _GUIDANCE.fullmatch(_compact(_content(guidance))):
        raise ValueError("issuer_fx_closing_guidance_missing")
    source = _attached_rate_source(quote, warning)
    if any(table.find(".//TABLE") is not None for table in (rates, quote, warning)):
        raise ValueError("issuer_fx_nested_table")
    return source


def _closing_rate_observations(opening: str, as_of: date) -> list[tuple[str, Decimal, int, int]]:
    rows: dict[int, list[tuple[int, str, int]]] = {}
    for node in source_nodes(opening):
        if node.table == 0 and node.row is not None and node.column is not None:
            # The known grouped heading is merged, but period and rate rows never are.
            if node.row >= 2 and (node.colspan != 1 or node.rowspan != 1):
                raise ValueError("issuer_fx_merged_rate_cell")
            rows.setdefault(node.row, []).append((node.column, _compact(node.text), node.start))
    period_rows = [
        (row, cells)
        for row, cells in rows.items()
        if cells and all(_PERIOD.fullmatch(text) for _, text, _ in cells)
    ]
    closing_labels = [
        (row, column)
        for row, cells in rows.items()
        for column, text, _ in cells
        if text == "기말환율"
    ]
    if len(period_rows) != 1 or len(closing_labels) != 1 or closing_labels[0][1] != 0:
        raise ValueError("issuer_fx_period_or_rate_ambiguous")
    period_index, periods = period_rows[0]
    rate_index = closing_labels[0][0]
    values = rows[rate_index][1:]
    if period_index >= rate_index or [c[0] for c in periods] != [c[0] for c in values]:
        raise ValueError("issuer_fx_period_rate_columns_mismatch")

    observations: list[tuple[str, Decimal, int, int]] = []
    for (column, period, _), (_, literal, offset) in zip(periods, values, strict=True):
        start, end = period.split("~")
        if start > end:
            raise ValueError("issuer_fx_period_order")
        if end == f"{as_of:%Y.%m}":
            if _RATE.fullmatch(literal) is None or Decimal(literal) <= 0:
                raise ValueError("issuer_fx_invalid_closing_rate")
            observations.append((period, Decimal(literal), column + 1, offset))
    if len({rate for _, rate, _, _ in observations}) != 1:
        raise ValueError("issuer_fx_closing_rate_missing_or_conflicting")
    return observations


def _closing_rate(
    opening: str, as_of: date, opening_line: int, metadata: NativeReportMetadata
) -> ClosingRate:
    if as_of.day != monthrange(as_of.year, as_of.month)[1] or as_of > metadata.period_end:
        raise ValueError("issuer_fx_closing_month_required")
    source = _closing_rate_source(opening)
    observations = _closing_rate_observations(opening, as_of)
    if as_of == metadata.period_end:
        cover_period = f"{metadata.period_start:%Y.%m}~{metadata.period_end:%Y.%m}"
        observations = [item for item in observations if item[0] == cover_period]
        if len(observations) != 1:
            raise ValueError("issuer_fx_cover_rate_period_required")
    return ClosingRate(
        observations[0][1],
        " / ".join(period for period, _, _, _ in observations),
        source,
        "III 재무에 관한 사항 / 기말환율 / "
        + ", ".join(
            "line {} col {}".format(opening_line + opening.count("\n", 0, offset), column)
            for _, _, column, offset in observations
        ),
        metadata.period_end,
    )


def _reference_tables(text: str, group_end: int, subsection_end: int) -> ReportSection:
    tail = text[group_end : min(group_end + _SECTION_LIMIT, subsection_end + len("</SECTION-2>"))]
    start = _BLANK.match(tail)
    assert start is not None
    header = _TABLE.match(tail, start.end())
    if header is None:
        raise ValueError("issuer_fx_adjacent_reference_missing")
    gap = _BLANK.match(tail, header.end())
    assert gap is not None
    balance = _TABLE.match(tail, gap.end())
    if balance is None:
        raise ValueError("issuer_fx_adjacent_reference_missing")
    following = _BLANK.match(tail, balance.end())
    assert following is not None
    if not tail.startswith(("<TABLE-GROUP ", "</SECTION-2>"), following.end()):
        raise ValueError("issuer_fx_reference_boundary")
    fragment = tail[header.start() : balance.end()]
    if [item.tag for item in _fragments(fragment)] != ["TABLE", "TABLE"]:
        raise ValueError("issuer_fx_reference_boundary")
    offset = group_end + header.start()
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1)
    locator = f"원화 참고 재무상태표 / line {line}:{column}"
    return ReportSection(fragment, locator, source_hash(fragment))


def issuer_krw_reference(
    document: bytes, native_section: ReportSection, as_of: date
) -> tuple[ReportSection, ClosingRate]:
    """Read only the observed scoped JPY reference form after validated source identity."""
    text = document.decode("utf-8")
    native_start = text.find(native_section.text)
    native_group = _NATIVE_BALANCE.match(native_section.text)
    if native_group is None or native_start < 0 or text.count(native_section.text) != 1:
        raise ValueError("issuer_fx_native_location_unverified")
    headings = _SectionHeadings(text, native_start)
    headings.feed(text)
    headings.close()
    if headings.parents or headings.native_scope is None:
        raise ValueError("issuer_fx_statement_scope_unverified")
    chapter, subsection = headings.native_scope
    statement = "재무제표" if native_group[1] == "S" else "연결재무제표"
    if (
        chapter is not headings.financial_chapter
        or chapter.first_subsection is None
        or not re.fullmatch(rf"[0-9]+\.{statement}", subsection.title)
        or not _BLANK.fullmatch(text[subsection.title_end : native_start])
    ):
        raise ValueError("issuer_fx_statement_scope_unverified")
    opening = text[chapter.title_end : chapter.first_subsection]
    metadata = read_native_metadata(document, periodic=True)
    rate = _closing_rate(opening, as_of, text.count("\n", 0, chapter.title_end) + 1, metadata)
    return _reference_tables(text, native_start + len(native_section.text), subsection.end), rate
