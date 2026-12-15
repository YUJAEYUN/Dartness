# Dartness 문서

사용자가 찾을 법인과 정보를 말하면 에이전트가 검증된 DART 도구를 조합해 조사하고, 필요한 항목과 근거를 전달합니다. 현금500억원은 첫 업무 사례이며 제품 전체의 고정 기능이 아닙니다.

## 먼저 읽을 것

| 궁금한 것 | 문서 |
|---|---|
| 무엇을 만들고 어떻게 업무를 수행하는가 | [업무 수행 기준](specs/agent-work-contract.md) |
| 어떤 값과 근거를 믿고 전달하는가 | [요구사항](specs/requirements.md) |
| 지금 가능한 것과 남은 것은 무엇인가 | [시스템 상태](system-status.md) |
| 다음 작업은 무엇인가 | [작업 상태](work-state.md) |
| 한 문장으로 요청하면 어떻게 엑셀까지 나오나 | [사용 설명서와 시스템 구성도](design/architecture.md) |
| 어떤 실제 요청을 다루는가 | [업무 사례](specs/query-types.md) |
| 공시를 찾고 원문을 가져오려면 | [공시 도구와 사용법](guides/filing-tools.md) |
| 코드를 어디서 찾아야 하는가 | [Python 탐색 지도](design/python-layout.md) |
| 개발 결과를 어떻게 확인하는가 | [개발 흐름](guides/development-workflow.md), [정합성 검사](consistency.md) |
| 사람에게 무엇을 맡기는가 | [위임 정책](guides/delegation.md) |
| 문서·위키·관리 화면은 어떻게 연결되는가 | [문서 운영](design/documentation.md), [관리 화면](design/management-screen.md) |

## 문서의 역할

사람이 읽는 docs가 기준이고 위키는 해당 원본·코드·테스트를 찾아주는 지도입니다. 설계 방향과 이미 확인한 구현을 구분합니다. 평가·근거·브리핑은 당시의 실행 기록이며 현재 요구사항을 대신하지 않습니다. 기존 현금 도구의 계약과 실제 실행 기록은 그대로 유지합니다.
