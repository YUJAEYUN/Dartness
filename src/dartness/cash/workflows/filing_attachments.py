"""Bind a quarterly or annual attachment to the single main filing in DART's family menu."""

import re
from dataclasses import replace
from datetime import date
from html.parser import HTMLParser

from dartness.disclosures.types import Disclosure

_MISMATCH = "attachment_history_mismatch"
_QUARTER = re.compile(r"분기보고서 \([0-9]{4}\.09\)")
_ANNUAL = re.compile(r"사업보고서 \([0-9]{4}\.12\)")
_ADDED = "[첨부추가]"
_REVISED = "[첨부정정]"
_CONTROLS = "내부회계관리제도운영보고서"
_GROUP = "연결감사보고서"


def _revises_attachment(main: Disclosure, update: Disclosure) -> bool:
    if _QUARTER.fullmatch(main.report_name):
        if main.remarks != "정" or main.filed_on != update.filed_on:
            return False
    elif _ANNUAL.fullmatch(main.report_name):
        if main.remarks not in ("정", "정연") or main.filed_on > update.filed_on:
            return False
    else:
        return False
    expected = replace(
        main,
        receipt=update.receipt,
        filed_on=update.filed_on,
        report_name=_REVISED + main.report_name,
        remarks=main.remarks.removeprefix("정"),
    )
    return update.receipt != main.receipt and expected == update


def attachment_body(rows: tuple[Disclosure, ...]) -> Disclosure:
    """Narrow only the observed filing forms. The body must still prove the link."""
    if len(rows) == 1:
        (main,) = rows
        title = main.report_name.removeprefix(_ADDED)
        if (
            not main.remarks
            and title != main.report_name
            and (_QUARTER.fullmatch(title) or _ANNUAL.fullmatch(title))
        ):
            return main
    if len(rows) == 2:
        main, update = sorted(rows, key=lambda row: row.report_name.startswith(_REVISED))
        if _revises_attachment(main, update):
            return main
    raise ValueError("unsupported_periodic_filing")


class _Attachments(HTMLParser):
    """Read the att selector on the same main page used for the family check."""

    def __init__(self) -> None:
        super().__init__()
        self.active = False
        self.seen = False
        self.value: str | None = None
        self.text: list[str] = []
        self.documents: set[str] = set()
        self.labels: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.active:
            if tag == "select" and dict(attrs).get("id") == "att":
                if self.seen:
                    raise ValueError(_MISMATCH)
                self.active = self.seen = True
            return
        if tag != "option" or self.value is not None or len(attrs) != 1:
            raise ValueError(_MISMATCH)
        self.value = dict(attrs).get("value")
        if not self.value:
            raise ValueError(_MISMATCH)
        self.text = []

    def handle_data(self, data: str) -> None:
        if self.value is not None:
            self.text.append(data)
        elif self.active and data.strip():
            raise ValueError(_MISMATCH)

    def handle_endtag(self, tag: str) -> None:
        if not self.active:
            return
        if tag == "select" and self.value is None:
            self.active = False
            return
        if tag != "option" or self.value is None:
            raise ValueError(_MISMATCH)
        label = "".join("".join(self.text).split())
        if self.value == "null" and label == "+첨부선택+":
            self.value = None
            return
        match = re.fullmatch(r"rcpNo=([0-9]{14})&dcmNo=([0-9]+)", self.value)
        if not match or match[2] in self.documents:
            raise ValueError(_MISMATCH)
        self.documents.add(match[2])
        self.labels.append((match[1], label))
        self.value = None


def _quarterly(main: Disclosure, update: Disclosure, labels: list[tuple[str, str]]) -> bool:
    day = main.filed_on.strftime("%Y.%m.%d")
    if main == update:
        own = (main.receipt, day + "[추가]분기검토보고서")
        group = (main.receipt, day + "[추가]분기연결검토보고서")
        return labels in ([own], [own, group])
    return labels == [
        (update.receipt, day + "[정정]분기검토보고서"),
        (main.receipt, day + "분기검토보고서"),
    ]


def _annual(
    main: Disclosure, update: Disclosure, labels: list[tuple[str, str]], observed: date
) -> bool:
    # The original menu must include the same type of report as any corrected attachment.
    originals = ["감사보고서", "감사의감사보고서", "내부감시장치에대한감사의의견서", _CONTROLS]
    if "연" in main.remarks:
        originals.append(_GROUP)
    originals.extend(["영업보고서", "정관"])
    day = main.filed_on.strftime("%Y.%m.%d")
    if labels[1:] != [(main.receipt, day + name) for name in originals]:
        return False
    receipt, label = labels[0]
    if receipt != update.receipt:
        return False
    if main != update:
        return label == update.filed_on.strftime("%Y.%m.%d") + "[정정]" + _CONTROLS or (
            _GROUP in originals
            and label == update.filed_on.strftime("%Y.%m.%d") + "[정정]" + _GROUP
        )
    match = re.fullmatch(r"([0-9]{4}\.[0-9]{2}\.[0-9]{2})\[추가\]자기주식보고서", label)
    if not match:
        return False
    try:
        added = date.fromisoformat(match[1].replace(".", "-"))
    except ValueError:
        return False
    return main.filed_on < added <= observed


def verify_attachment(
    main: Disclosure, items: tuple[Disclosure, ...], body: bytes, observed: date
) -> str:
    """A listing remark alone cannot identify the document that changed."""
    update = main
    if not main.report_name.startswith(_ADDED):
        revisions = tuple(row for row in items if row.report_name == _REVISED + main.report_name)
        if len(revisions) != 1 or not _revises_attachment(main, revisions[0]):
            raise ValueError("correction_unresolved")
        (update,) = revisions
    parser = _Attachments()
    parser.feed(body.decode("utf-8"))
    parser.close()
    if _QUARTER.fullmatch(main.report_name.removeprefix(_ADDED)):
        valid = _quarterly(main, update, parser.labels)
    else:
        valid = _annual(main, update, parser.labels, observed)
    if parser.active or not valid:
        raise ValueError(_MISMATCH)
    return update.receipt
