"""Explicit third-quarter titles in DART errata and the evidence for their qualifiers."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Self
from xml.etree import ElementTree

from dartness.disclosures.document import NativeReportMetadata


@dataclass(frozen=True)
class QuarterTitle:
    text: str
    year: str | None
    term: str | None

    @classmethod
    def parse(cls, title: str) -> Self | None:
        match = re.fullmatch(
            r"(?:(?P<year>[0-9]{4})년 |제(?P<term>[1-9][0-9]*)기 )?3분기(?: 분기| ?)보고서",
            title,
        )
        return cls(title, match["year"], match["term"]) if match else None

    def check_listing(self, original: str, correction: str) -> None:
        match = re.fullmatch(r"분기보고서 \(((?!0000)[0-9]{4})\.09\)", original)
        if (
            not match
            or correction != "[기재정정]" + original
            or (self.year is not None and self.year != match[1])
        ):
            raise ValueError("report_period_mismatch")


def verified_quarter_term(
    titles: tuple[QuarterTitle, ...], metadata: tuple[NativeReportMetadata, ...]
) -> str:
    """Return the term confirmed by both captions and all explicit notice qualifiers."""
    if len(metadata) != 2 or not titles:
        raise ValueError("report_period_mismatch")
    # September alone is insufficient for a non-calendar fiscal year.
    year = metadata[0].period_end.year
    for meta in metadata:
        if (
            meta.report_code != "11013"
            or meta.period_start != date(year, 1, 1)
            or meta.period_end != date(year, 9, 30)
        ):
            raise ValueError("report_period_mismatch")
    terms = {_cover_term(meta.cover.text) for meta in metadata}
    if len(terms) != 1:
        raise ValueError("report_period_mismatch")
    (term,) = terms
    for title in titles:
        if title.year not in (None, str(year)) or title.term not in (None, term):
            raise ValueError("report_period_mismatch")
    return term


def _cover_term(cover: str) -> str:
    # Read only the cover caption, never a term in a table or an errata paragraph.
    try:
        root = ElementTree.fromstring(cover)
    except ElementTree.ParseError as error:
        raise ValueError("report_period_mismatch") from error
    titles = root.findall("COVER-TITLE")
    caption = " ".join(text for p in root.findall("P") for text in p.itertext()).strip()
    term = re.fullmatch(r"\(\s*제\s*([1-9][0-9]*)\s*기(?:\s*3분기)?\s*\)", caption)
    visible = " ".join(root.itertext())
    if (
        len(titles) != 1
        or "".join("".join(titles[0].itertext()).split()) != "분기보고서"
        or not term
        or len(re.findall(r"제\s*[0-9]+\s*기", visible)) != 1
        or re.search(r"[124]\s*분기", visible)
    ):
        raise ValueError("report_period_mismatch")
    return term[1]
