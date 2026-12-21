"""Recognize complete titles of notices distinct from periodic cash statements."""

import re
from datetime import date

_FILING_EXTENSION = re.compile(
    r"(?:\[기재정정\])?사업보고서제출기한연장신고서\s*\((?!0000)[0-9]{4}\.(?:0[1-9]|1[0-2])\)"
)
_OVERSEAS_NOTICE = re.compile(
    r"해외증권거래소등에신고한사업보고서등의국내신고(?:\(자회사의 주요경영사항\))?"
)
_HALF_YEAR_DELAY = re.compile(
    r"기타경영사항\(자율공시\) +\((?!0000)[0-9]{4}년 반기보고서\(반기검토보고서\) 제출 지연\)"
)


def periodic_notice(title: str) -> bool:
    """These titles mention periodic reports but are not the reports themselves."""
    return any(
        pattern.fullmatch(title.strip())
        for pattern in (_FILING_EXTENSION, _OVERSEAS_NOTICE, _HALF_YEAR_DELAY)
    )


_INSIDER_PLAN = "임원ㆍ주요주주특정증권등거래계획철회보고서"
_MEETING = re.compile(r"\[기재정정\]주주총회소집결의\s*\(임시주주총회-철회\)")

# The regulator publishes both a status prefix and a separate dated notice.
_REGISTRATION = r"증권신고서\((?:지분증권|합병|주식의포괄적교환ㆍ이전)\)"
_DECISION = (
    r"주요사항보고서\((?:자기주식 ?처분|주식교환ㆍ이전|회사합병|감자|유상증자|전환사채권 ?발행)"
    r" ?결정\)"
)
_AMENDMENT = r"(?:\[(?:기재정정|첨부정정|첨부추가)\])?"
_FILED = r"\( ?(?P<filed>[0-9]{4}\.[0-9]{2}\.[0-9]{2})\. 제출 "
_ORDERS = (
    re.compile(r"\[정정제출요구\]" + _AMENDMENT + _REGISTRATION),
    re.compile(r"\[정정명령부과\]" + _AMENDMENT + _DECISION),
    re.compile("정정신고서제출요구" + _FILED + _REGISTRATION + r" ?\)"),
    re.compile("정정명령부과" + _FILED + _DECISION + r" ?\)"),
)

# Match the entire agenda inside the notice, including any joint decisions.
_MANAGEMENT = re.compile(
    r"기타주요경영사항(?:\(자회사의 주요경영사항\)|\(종속회사의주요경영사항\))? ?\((.+)\)"
)
_ROUND = r"제[1-9][0-9]*(?:,[1-9][0-9]*)*회차?"
_PLACEMENT = (
    r"(?:소액공모 제3자배정|제3자 ?배정|주주배정|주주배정후 실권주 일반공모"
    r"|일반공모|일반공모증자\(소액공모\))"
)
_ALLOCATION = r"\((?:제3자배정(?:-소액공모)?|주주배정증자|주주배정 ?후 실권주 일반공모)\)"
_AGENDAS = (
    rf"(?:{_PLACEMENT} )?유상증자(?: ?결정)?[ -]?철회",
    rf"유상증자 ?결정{_ALLOCATION}[ -]?철회",
    r"제3자배정 유상증자결정 철회 및 경영권 변경 등에 관한 계약 해제",
    r"주요사항보고서\(유상증자\) ?철회",
    rf"(?:제3자배정 )?유상증자 및 {_ROUND} 전환사채권 발행 결정 철회",
    rf"{_ROUND}(?:, {_ROUND})? (?:무기명식 (?:무이권부 )?무보증 사모 )?"
    r"전환사채권? ?발행 ?결정 철회(?:의 건)?",
    rf"자기 전환사채\({_ROUND}\) 매도결정 철회",
    rf"자기 전환사채 매도 결정\({_ROUND}\) 철회의 건",
    r"전환사채\([1-9][0-9]*,[1-9][0-9]*회차\)및 타법인주식 취득결정 철회의 건",
    r"타법인 주식 및 출자증권 (?:양도|처분|취득)결정 철회",
    r"회사 ?합병 ?결정(?: 및 임시주주총회 소집(?:결의)?)? 철회",
    r"임시주주총회 소집(?:결의)? 철회",
    r"(?:영업양수|유형자산 양수결정|자기주식 처분 결정|주식병합결정"
    r"|회사분할결정|해외증권시장 주권등 상장 결정) 철회",
)
_CORRECTED_ACTIONS = (
    r"(?:신규시설투자등|타법인주식및출자증권(?:처분|취득)결정)(?:\(자율공시\))? ?\(철회\)",
    r"(?:영업양수결정|해외증권시장주권등상장결정)\(종속회사의주요경영사항\) ?\(철회\)",
    r"전환사채\(해외전환사채포함\)발행후만기전사채취득 ?\(철회\)",
    r"(?:주권관련사채권의처분결정|주주총회소집결의) ?\(철회\)",
    r"주식병합결정 ?(?:\(철회\)|\(\(철회\)\))",
    r"주요사항보고서\(회사합병결정\)\(자회사의 주요경영사항\) ?\(철회\)",
    r"주주명부폐쇄기간또는기준일설정 ?\(임시주주총회-철회\)",
    rf"증권발행결과\(자율공시\) ?\({_ROUND}CB-철회\)",
    r"기타주요경영사항 ?\(자기주식 처분 결정 철회\)",
    r"수시공시의무관련사항\(공정공시\) ?\(주주가치 제고를 위한 현물배당 계획 안내-철회\)",
)


def _transaction_withdrawal(title: str) -> bool:
    if notice := _MANAGEMENT.fullmatch(title):
        return any(re.fullmatch(pattern, notice[1]) for pattern in _AGENDAS)
    if title.startswith("[기재정정]"):
        action = title.removeprefix("[기재정정]")
        return any(re.fullmatch(pattern, action) for pattern in _CORRECTED_ACTIONS)
    return title == "주권매매거래정지해제 (합병결정 철회)"


def _transaction_order(title: str) -> bool:
    for pattern in _ORDERS:
        if match := pattern.fullmatch(title):
            if filed := match.groupdict().get("filed"):
                try:
                    date.fromisoformat(filed.replace(".", "-"))
                except ValueError:
                    return False
            return True
    return False


def separate_transaction(title: str) -> bool:
    """Only called for possible withdrawals or orders. Unknown titles stay under review."""
    if title == _INSIDER_PLAN or _MEETING.fullmatch(title.strip()):
        return True
    normalized = re.sub(" +", " ", title.strip())
    return _transaction_withdrawal(normalized) or _transaction_order(normalized)
