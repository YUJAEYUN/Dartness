"""Common source identities and data shapes; no collection or financial workflow."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

type Fetch = Callable[[str, dict[str, str]], bytes]
type FinancialBasis = Literal["separate", "individual", "standalone", "consolidated"]


@dataclass(frozen=True)
class GuardedFetch:
    """A fetch that reserves capacity separately for each physical request."""

    send: Callable[[str, dict[str, str], Callable[[], None]], bytes]


type FetchSource = Fetch | GuardedFetch


def fetch_with_reservation(
    fetch: FetchSource, endpoint: str, params: dict[str, str], reserve: Callable[[], None]
) -> bytes:
    if isinstance(fetch, GuardedFetch):
        return fetch.send(endpoint, params, reserve)
    reserve()
    return fetch(endpoint, params)


@dataclass(frozen=True)
class Disclosure:
    receipt: str
    corp_code: str
    corp_name: str
    corp_cls: str
    stock_code: str
    report_name: str
    filed_on: date
    filer_name: str
    remarks: str

    @property
    def source_url(self) -> str:
        return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={self.receipt}"


@dataclass(frozen=True)
class ReportSection:
    text: str
    locator: str
    sha256: str
    kind: Literal["tagged_balance", "own_statement", "cash_flow"] = "tagged_balance"
