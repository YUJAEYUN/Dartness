# 다음 작업

에이전트가 기존 DART 도구를 조합해 업무를 수행하는 방향으로 정리합니다. 시작 기준은 [업무 수행 기준](specs/agent-work-contract.md), 파일 위치는 [Python 탐색 지도](design/python-layout.md)입니다. 완료 이력은 [작업 결과](work-results.md)·브리핑·GitHub에서 확인하며 이 파일에 누적 복제하지 않습니다.

## 현재 상태

- 코드가 표를 읽지 못한 회사는 [에이전트가 금액 위치를 찾고 코드가 원문과 대조](specs/cash-cell-review.md#hold-release)하면 보류를 해제합니다. [두 회사의 공개 공시로 검증](evaluations/cash-cell-review-2026.md#real-cells-277)한 결과 에이펙스인텍은 두 표의 금액이 일치했고 판도라티비는 기수가 달라 보류했습니다. 12월 9일 저장본에서는 최신 공시를 검증한 기록이 부족해 에이펙스인텍의 기존 보류를 유지했습니다. 12월 9일 저장본은 현재의 두 표 대조 기준을 통과하지 못했습니다. [12월 28일 전수 조사와 남은 문제](https://github.com/YUJAEYUN/Dartness/issues/269)는 별도로 추적합니다. 외화 환산, 연결만 공시한 외국법인, 기말일을 적지 않은 표는 사용자가 기준을 정해야 합니다.

- [현금 M1](https://github.com/YUJAEYUN/Dartness/milestone/1)을 다시 열었습니다. [전수 발행 조건](specs/universe-cash-run.md#m1-release)을 [#269](https://github.com/YUJAEYUN/Dartness/issues/269)에서 확인합니다. [공시 목록만 수집](guides/filing-tools.md#market-window)하면 기간마다 명부를 다시 받지 않습니다. 12월 28일에는 2,775곳을 조사했고 261곳의 금액이 남았습니다. [정정표와 회계기간 대조](briefings/0281-cash-corrections.md)를 적용한 새 조사에서 명부·공시 이력·금액을 다시 확인합니다. [누락 없는 조회](specs/universe-cash-run.md#complete-roster)를 요청하면 이 자료로는 최종 파일을 만들 수 없습니다.

- [업무별 파일 목록](design/python-files.md)에서 코드와 테스트를 함께 찾습니다. 공통 처리와 현금·채무증권의 [의존성 검사](consistency.md#arch-002)는 기존 Python 테스트에서 실행합니다.

- [채무증권 발행과 주관 이력](specs/debt-issuance.md)은 원문을 검토한 발행 건을 저장합니다. 23개사 표본을 재검증했습니다. 새 공시의 자동 연결과 외부 저장소는 아직 적용하지 않았습니다.

- [정정표 날짜와 보고서명](briefings/0261-errata-formats.md)을 대조해 같은 날 제출한 20곳 중 4곳을 추가로 판정했습니다. [후속 평가](evaluations/cash-xbrl-2026.md#sls-correction)와 최초 전수 조회를 구분합니다.

- [보류한 공시 추가 조사](briefings/0259-filing-evidence.md)는 최신 공시를 먼저 고르고, 필요하면 XBRL과 이전 분기를 대조합니다. [네 회사의 원문과 보류 392곳 재검증](evaluations/cash-xbrl-2026.md)에서 확인한 범위와 남은 차이를 확인합니다.

- [공시별 재무 API 선택](specs/cash-financial-api.md#automatic-routing)은 사업연도가 확인된 공시만 대조합니다. 같은 묶음에서도 어려운 표는 부모가 독립 검토에 연결할 수 있습니다. [저장 자료 재실행과 권한 한계](evaluations/cash-cell-review-2026.md#per-filing-257)를 구분합니다.

- [한 공시의 두 잔액이 다르면](specs/cash-query-contract.md#statement-comparison) 판정을 보류합니다. [독립 검토](specs/cash-cell-review.md#statement-review)로 두 칸을 다시 찾을 수 있습니다. [원문 36건 대조와 두 세션의 9건 평가](evaluations/cash-cell-review-2026.md#statement-comparison)를 구분합니다.

- [현금흐름표 기말 잔액 대조](briefings/0280-cash-flow-xbrl.md) 방식을 수정했습니다. 12월 28일 같은 사유로 보류된 24곳의 원문과 XBRL을 다시 확인했습니다. 24곳 모두 금액이 일치했습니다. 기존 전수 조사 판정은 유지했습니다.

- [전수 조사 시 추가 대조](specs/universe-cash-run.md#xbrl-recheck)는 같은 공시의 최신 원문과 XBRL을 확인합니다. [175곳의 재현 기록](https://github.com/YUJAEYUN/Dartness/issues/274)과 실제 전수 실행을 구분합니다. 자료가 빠지거나 금액이 다르면 조건 미달로 세지 않습니다.

- [나머지 247곳 조사](specs/latest-cash-source.md#notice-replay-247)에서 공시 제목을 구분해 9곳의 최신 보고서를 추가로 찾았습니다. 다른 날의 분기 정정은 원본과 정정본 양쪽의 두 표까지 확인합니다. [사후 조사 결과](https://github.com/YUJAEYUN/Dartness/issues/272)는 전수 자동 판정과 구분합니다.

- [철회·정정으로 멈춘 145곳](specs/latest-cash-source.md#notice-replay-145) 중 132곳은 최신 보고서를 고를 수 있습니다. 철회신고서 12곳의 제출사유와 탑선의 정정 관계는 별도로 확인했습니다. [전수 재검증](https://github.com/YUJAEYUN/Dartness/issues/269)에서 자동 판정과 사후 대조를 구분합니다.

- [최신·분할 조회에서 검토를 켜면](specs/cash-cell-review.md#native-parent) 부모가 한 번에 한 역할씩 세션을 연결할 수 있습니다. [저장 자료로 원래 명단과 검토 기록을 대조](evaluations/cash-cell-review-2026.md#native-parent)했습니다. 기본 실행과 GitHub Actions에서는 세션을 부르지 않습니다.

- [Dartness 사용 설명서와 시스템 구성도](design/architecture.md)에서 조건 질문, 원문 검증, 별도 검토와 파일 확인을 따라갑니다. 12월 9일 최초 결과와 보완 엑셀을 구분하고 당시 보류된 392곳의 사유를 정리했습니다.

- [원문과 DART 화면의 현금 금액이 다르면](specs/cash-report-slice.md#table-link) 두 값을 보류합니다. 저장본 통합도 금액 차이와 링크 실패를 구분합니다.
- 현금 조회에서 공시 표기나 저장한 조건이 다르면 [어느 단계에서 멈추는지](briefings/0241-cash-consistency.md) 확인합니다. 저장본 통합과 요약은 같은 조회 조건을 검사하고, 통합 시 보관 원문을 다시 대조합니다.
- Python 함수의 분기가 늘어난 PR은 [함수별 복잡도 기준](guides/quality-guards.md#complexity)에서 통과·차단 사례와 로컬 검사 방법을 확인합니다.
- 대시보드에서 [실행 경로](design/execution-observation.md)와 [시스템 지도](system-status.md#system-map)를 볼 수 있습니다. 실행 경로에는 공개 표본의 요청과 엑셀, 직접 가져온 기록을 표시합니다. 현금 보고서에서는 조건·처리 건수·충족 법인의 공시 근거를 확인할 수 있습니다. 개별 결과 셀의 경로와 Cloud 자동 관측은 미연결입니다.
- 공시 수집 도구를 추가할 때는 [수집과 판정 분리 기준](consistency.md#arch-002)에서 공통 코드와 평가용 코드의 위치를 확인합니다.
- [조건 확인과 일괄 조회](specs/cash-survey.md#survey-export)는 엑셀 도구 없이 동작합니다. 전수·분할 실행은 엑셀 파일을 반드시 만듭니다. 변경할 때는 [저장 도구가 없을 때의 동작](briefings/0237-cash-excel-boundary.md)을 확인합니다.
- 현금 조회의 수집·최신 공시 선택·재무 API 대조·엑셀 검증을 수정할 때는 [코드와 테스트 위치](design/python-layout.md#cash-workflow)에서 시작합니다. 변경 전후 대조 범위는 [공시 수집과 결과 통합](briefings/0231-cash-workflow.md), [실행 중단과 금액 칸 검증](briefings/0235-cash-execution.md)에서 확인합니다.
- [현금 조회 결과와 원문 대조](briefings/0229-cash-integrity.md)에서 기수·날짜·재무 범위의 충돌을 확인합니다. 전수 결과를 합칠 때 보관 원문과 엑셀을 다시 대조하고 선택한 확인 내역을 보존합니다.
- 저장한 현금 결과를 화면에서 열 때 [충족 행의 조건과 원문 기록](design/execution-observation.md#cash-report-review)을 대조합니다. 허용 기간, 재무 범위, 원문 숫자와 단위를 환산한 값에 충돌이 있으면 파일을 거절합니다. 사용자가 금액을 쉽게 찾고 후보를 추릴 수 있었다고 답해 [실사용 평가 #212](https://github.com/YUJAEYUN/Dartness/issues/212)를 마쳤습니다.
- 현금 결과의 엑셀과 대시보드는 검증 기록에서 원문 금액의 정확한 위치를 읽습니다. 보관된 공식 표 418개에 금액 강조 링크를 적용한 보완 엑셀을 다시 열어 확인했습니다. [근거 금액 바로가기](specs/cash-report-slice.md#table-link) · [작업 #206](https://github.com/YUJAEYUN/Dartness/issues/206)
- 저장한 공시는 [원문 검색과 위치 재확인](guides/filing-tools.md#search)에 재사용합니다. 새 업무에서 누락 여부는 [독립 대조 절차](guides/filing-tools.md#independent-review)를 따릅니다. [주식보상 6건](evaluations/filing-search-compensation.md)과 [TRY 7건](evaluations/filing-search-try.md)은 개발용 표본입니다. 새 표본 평가와 유형별 자동 판정은 남아 있습니다.
- 공시 목록과 원문 가져오기는 [도구 목록과 사용법](guides/filing-tools.md)에서 시작합니다. 한 법인의 목록에서 고른 접수번호를 원문과 함께 저장하고, 같은 저장본을 현금 검증에 전달할 수 있습니다. [선택 공시 연결 브리핑](briefings/0180-filing-selection-handoff.md)
- 현재 구현은 공통 DART 수집과 현금 추출/API 대조·최신 선택·날짜/단위/금액 검사·엑셀·같은 실행의 저장/재개·제한된 원문 해석 연결입니다. 현금500억원은 사용자 입력 조건이며 첫 검증 사례입니다.
- 요청에 명시된 현금 조건과 실제 공시 검색 범위를 [실행 전에 검사](guides/intake-cash-execution.md)합니다. 사용자 확인은 런타임이 받고, 수집 전 검사 결과를 같은 실행 설정과 대조합니다.
- 최신 현금 조회는 제목에서 명확히 이전 기간으로 확인된 첨부정정·첨부추가를 전체 제출 이력에 남기고, 최신 기간의 원문을 고를 때만 제외합니다. [최신 공시 선택 기준](specs/latest-cash-source.md#older-attachments)
- 임원·주요주주 거래계획 철회를 별개 공시로 확인하면 최신 정기보고서 검증을 이어갑니다. 저장한 2,768곳의 목록을 대조해 원문 확인 후보 41곳을 찾았고 뉴인텍의 실제 원문과 금액을 검증했습니다. [철회 확인 기준](specs/latest-cash-source.md#filing-withdrawals) · [이슈 #200](https://github.com/YUJAEYUN/Dartness/issues/200)
- PR #169는 역할별 패키지와 세 가지 자동 의존성 경계를 반영했습니다. Python1312개·화면132개·독립 리뷰·PR/main CI·운영 반영 근거는 [완료 이슈 #168](https://github.com/YUJAEYUN/Dartness/issues/168)에 있습니다. 구조 검사가 모든 공시의 정확성을 증명하지는 않습니다.
- 12월 9일 실제 상장법인 2,768곳에서 최신 12개월·법인 자체·현금및현금성자산 500억 원 이상을 조회했습니다. 충족 415곳, 미충족 1,961곳, 확인 필요 392곳, 미처리 0곳입니다. 금액을 판정한 2,376곳의 원문과 중단 뒤 재개를 대조해 #121을 닫았습니다. [전수 실행 기록](https://github.com/YUJAEYUN/Dartness/issues/121)
- 전체 등록법인의 정기보고서 후보는 월별 전체 공시 목록에서 찾습니다. 2026-11-27 공개 공시 2,189건으로 후보 탐색을 검증했습니다. 저장한 목록에서 접수번호를 확인해 기존 원문 도구에 전달할 수 있습니다. [후보 탐색 계약](specs/filing-tools.md#discover) · [실행 기록](https://github.com/YUJAEYUN/Dartness/actions/runs/48200271427)
- 12월 8일 실조회에서 발견한 점 표기 [표지 날짜](specs/latest-cash-source.md#native-cover-dates)를 읽도록 보강했습니다. 경방·경동제약의 원문 재생에서 이를 확인했습니다. [이슈 #189](https://github.com/YUJAEYUN/Dartness/issues/189)
- 엔화로 표시한 재무상태표는 같은 공시의 [원화 참고표](specs/cash-query-contract.md#issuer-krw-reference)와 기말환율이 맞을 때 원화 조건을 판정합니다. JTC 반기보고서의 2026-08-31 별도 현금 44,169,231,806원으로 확인했습니다. [이슈 #195](https://github.com/YUJAEYUN/Dartness/issues/195)
- 연간 보고서의 [공식 재무제표 절](specs/cash-table-extraction.md#standalone-annual-format)에서 법인 자체 재무상태표의 날짜·단위·금액 칸을 확인할 수 있습니다. 질경이·프로젠·제노텍의 현금과 판도라티비의 기간 충돌을 저장 원문으로 검증했습니다. [작업 브리핑](briefings/0208-own-balance-format.md)
- 같은 날 제출된 분기보고서 원본과 정정본의 공식 관계가 확인되면 일괄 수집기가 정정표를 가져옵니다. 저장·재개에서 같은 출처와 관측 시각으로 정정본의 금액을 다시 검증합니다. [같은 날의 분기보고서 정정](specs/latest-cash-source.md#same-day-quarterly-correction) · [작업 이슈 #213](https://github.com/YUJAEYUN/Dartness/issues/213)
- 재무상태표에서 계정 부재를 확인하면 같은 공시의 [현금흐름표 당기말](specs/cash-table-extraction.md#closing-cash-flow)을 검증합니다. 엑셀에 근거가 된 표를 표시하고 해당 금액으로 연결합니다. [금융업 현금 기준 #57](https://github.com/YUJAEYUN/Dartness/issues/57)
- Codex·Claude Code에서 기존 도구를 조합합니다. 현재 네이티브 연결 근거는 Codex 사례입니다. [검토 세션 전체의 권한 제한](https://github.com/YUJAEYUN/Dartness/issues/266)은 별도로 검증합니다.

## 진행 중인 작업

- 전체 등록법인의 공시 후보 탐색과 현금 전수 조회에서 DART가 호출 한도 초과를 반환하면 다음 키로 이어갑니다. 예산과 체크포인트에는 전환에 사용한 모든 요청을 포함합니다. [키 전환 계약](specs/filing-tools.md#api-key-failover) · [작업 이슈 #203](https://github.com/YUJAEYUN/Dartness/issues/203)
- 실제 업무에서 도구를 조합해 필요한 공시 근거에 도달하는지 확인합니다. [실제 표 구조 평가](evaluations/cash-cell-review-2026.md#public-table-structure)에서 병합 머리글과 단위 표의 위치를 확인했습니다. 중첩·긴 병합의 거절과 추가 검증 범위는 [도구 개선 이슈 #172](https://github.com/YUJAEYUN/Dartness/issues/172)에서 이어갑니다.
- 기존 도구로 수행 가능한 부분부터 확인하고 범용 엔진·등록형 모듈·고정 기능 목록을 먼저 구현하지 않습니다. 반복 가치나 정확성 필요가 확인된 처리만 검증 후 코드로 남깁니다.
- [M2](https://github.com/YUJAEYUN/Dartness/milestone/2)는 변경된 공시와 명부·기간 변화로 다시 조사할 법인을 골라 전체 재계산과 비교합니다. [목록 비교](guides/filing-tools.md#changes)는 첫 단계입니다. 자동 갱신과 전체 재계산 대조는 남아 있습니다.
- 최신 현금 조회에 전체 공시 목록을 법인별로 나눠 쓰는 시범 경로를 연결합니다. 다음 확인은 더 긴 실제 기간에서 개별 조회와의 일치, 공유 목록과 원문의 저장·재개입니다. [공유 목록 계약](specs/universe-cash-run.md#shared-market-listing)

## 다음에 정할 것

- 주식보상·위탁 증권사 조사 요청이 들어오면 제도/부여/지급 중 찾을 사실, 기간, 증권사의 역할 중 결과를 바꾸는 조건을 확인합니다.
- 한 업무 안의 복합 조건은 같은 법인·시점·범위인지와 AND/OR·정보 누락의 의미를 확인합니다. 현재 단일 조회 도구의 입력 제약은 유지합니다.

## 알려진 한계

- 임의 자연어 요청부터 전체 도구 조합·어려운 공시 검토·전수 누락 확인까지 자동으로 완주하는 제품은 미완료입니다. 각 기존 도구의 지원 입력과 원문 범위를 확인합니다.
- 현재 현금 도구의 배치·시간·저장·같은 날짜/코드/해시·DART 중단 정책을 유지합니다. 새 코드를 만들어 이를 우회하지 않습니다.
- 실제 공시에 원하는 정보가 없으면 확인하지 못한 정보로 남깁니다. 코드 보강이나 모델 합의로 없는 사실을 만들지 않습니다.
- 읽기 도구 격리는 확인했지만 전체 에이전트 도구 권한 격리는 미완료입니다. 정적 검사·문서 빌드·커버리지 숫자를 의미 정확성이나 권한 격리로 표현하지 않습니다.
- 고객 출력의 공통 원칙은 유지하되 현금 이외 업무의 정확한 열은 결과 예시로 확인해야 합니다.
