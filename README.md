# Dartness

**공시에서 조건에 맞는 법인을 찾고, 금액이 나온 표까지 바로 확인하세요.**

Dartness는 법인 영업팀이 제안할 회사를 추릴 때 쓰는 공시 조사 도구입니다. Codex나 Claude Code에 원하는 조건을 말하면 에이전트가 필요한 정보를 되묻고, Python 도구로 금융감독원 [DART](https://dart.fss.or.kr/) 자료를 대조합니다.

[시스템 지도](https://dartness.vercel.app/) · [현재 지원 범위](docs/system-status.md) · [실제 공시 대조 사례](docs/evaluations/cash-xbrl-2026.md) · [개발 문서](docs/index.md)

## 이렇게 요청해 보세요

> 지금 상장된 회사 중 현금및현금성자산이 500억 원 이상인 곳을 찾아줘. 법인명, 금액, 기준일을 엑셀로 정리하고 원문을 연결해 줘.

| 에이전트가 확인할 내용 | 답변 예시 |
|---|---|
| 회사마다 가장 최근 자료를 볼까요, 같은 날짜로 맞출까요? | 회사마다 가장 최근 자료로 봐 줘. |
| 얼마나 오래된 잔액까지 포함할까요? | 조회일 기준 12개월 이내로 해 줘. |

기본 범위는 **자회사를 합산하지 않은 법인 자체**입니다. 500억 원과 12개월은 이 예시에서 선택한 조건입니다. 최신 자료를 고르면 회사마다 잔액 기준일이 다를 수 있습니다.

결과에서는 법인명 링크로 공시 원문을 확인할 수 있습니다. 금액이 기준보다 작은 회사와 근거가 부족해 판단을 보류한 회사는 구분합니다. 공시상 현금 잔액만으로 당장 운용할 수 있는 여유 자금이나 상품 가입 의사를 알 수는 없습니다.

## 공시가 정정되면 어떻게 확인하나요?

에스엘에스바이오는 2026년 11월 16일에 9월 말 분기보고서를 제출하고 같은 날 현금흐름표를 정정했습니다. [정정표](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116002244&dcmNo=11662813&eleId=1&offset=956&length=6004&dtd=dart4.xsd#:~:text=2026.11.16)에는 시설장치 취득액이 빠졌다고 적혀 있습니다.

| 2026년 9월 30일 법인 자체 | 처음 제출한 금액 | 정정 후 금액 |
|---|---:|---:|
| 재무상태표의 현금및현금성자산 | 574,496,085원 | [574,496,085원](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116002244&dcmNo=11662813&eleId=24&offset=102088&length=26990&dtd=dart4.xsd#:~:text=574%2C496%2C085) |
| 현금흐름표의 기말 잔액 | 611,796,085원 | [574,496,085원](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116002244&dcmNo=11662813&eleId=27&offset=174730&length=21022&dtd=dart4.xsd#:~:text=574%2C496%2C085) |

두 표의 차이 **37,300,000원**이 정정 후 해소됐습니다. 정정본에서 확인한 잔액은 약 5.74억 원으로, 위 예시의 500억 원 조건에는 미달합니다. [검증 과정과 남은 한계](docs/evaluations/cash-xbrl-2026.md#sls-correction)

## 어떻게 동작하나요?

```mermaid
flowchart TD
    A[사용자가 원하는 법인과 조건을 설명] --> B[에이전트가 빠진 조건을 묻고 조회 기준 요약]
    B --> C[Python 도구로 공시 목록과 원문 수집]
    C --> D{정정 관계와 보고 기간이 맞나요?}
    D -->|예| E[법인 범위와 기준일, 단위, 금액 대조]
    D -->|근거 부족| H[판정 보류 사유 기록]
    E --> F{금액을 확인했나요?}
    F -->|예| G[조건과 비교해 해당 법인과 근거 전달]
    F -->|누락 또는 충돌| H
```

- **에이전트**가 요청을 해석하고 조사 순서와 도구를 선택합니다. 별도 모델 API를 추가하지 않아도 됩니다.
- **Python 도구**가 문서와 숫자를 대조합니다. 지원하는 공시는 OpenDART 재무 API나 저장한 XBRL 자료로 더 조사할 수 있습니다.
- **현재 지원하는 대표 업무**는 상장법인의 현금및현금성자산 금액 조회입니다. 공시 원문 검색과 특정 자산의 보유 사실을 검증하는 일은 다릅니다. [외화 자산·미국 채권·주식보상 등 유형별 지원 범위](docs/specs/query-types.md)를 확인하세요.

## 시작하기

### 에이전트로 실제 조회하기

저장소를 Codex 또는 Claude Code에서 열고 위 요청 예시를 입력하세요. 실시간 수집에는 [OpenDART](https://opendart.fss.or.kr/) 인증키가 필요합니다. `DART_API_KEY`는 실행 환경의 비밀값으로 설정하고 채팅·커밋·공개 실행 기록에 넣지 마세요.

[조회 조건 확인](docs/guides/query-intake.md) → [실행 준비와 한도](docs/guides/intake-cash-execution.md) → [현금 조회 스킬](.agents/skills/dartness-cash/SKILL.md)

### 인증키 없이 검증 사례 실행하기

Python 3.12가 설치된 환경에서 저장소 루트를 기준으로 실행합니다. 아래 명령은 macOS와 Linux 기준입니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q tests/cash/corrections/test_sls_cash_correction.py
```

저장한 공시 발췌본으로 두 가지를 확인합니다. 정정본의 현금이 두 표에서 일치하면 해당 금액으로 판정합니다. 두 정정표 모두 다른 분기를 가리키면 선택을 보류합니다. 이 테스트는 DART에 접속하지 않습니다.

## 개발에 참여한다면

사람이 읽는 [기준 문서](docs/index.md)에 요구사항을 정리합니다. [위키](docs/wiki/index.md)는 각 기준과 코드, 테스트를 연결합니다.

| 찾는 내용 | 시작할 곳 |
|---|---|
| 에이전트가 맡을 일과 사람이 결정할 일 | [업무 수행 기준](docs/specs/agent-work-contract.md) · [위임 기준](docs/guides/delegation.md) |
| 코드 위치와 실행 흐름 | [업무별 파일 목록](docs/design/python-files.md) · [기능별 시작점](docs/design/python-layout.md) · [시스템 구성](docs/design/architecture.md) |
| 변경 전후 확인할 사항 | [AGENTS.md](AGENTS.md) · [테스트 작성](docs/guides/testing.md) · [자동 검사](docs/guides/ci.md) |
| 진행 중인 일과 결정 기록 | [작업 상태](docs/work-state.md) · [작업별 요약](docs/briefings/index.md) |
