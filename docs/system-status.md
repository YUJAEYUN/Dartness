# 시스템 상태

상태: 2026-11-20 사용자와 정한 형식의 첫 버전입니다. 단계별 상태는 에이전트가 코드와 문서를 보고 판단했습니다. 사용자가 판단 근거를 확인하는 중입니다.

이 문서는 Dartness가 처리 흐름의 어디까지 만들어졌는지, 다음에 무엇을 하는지 멀리서 보기 위한 곳입니다. 세션을 이어갈 때 읽는 [작업 상태](work-state.md)와 목적이 다릅니다. 기준 원본은 각 단계에 연결한 docs이며, 이 문서는 그 상태를 모아 보여줍니다. 개념적인 역할 구분은 [구조와 판단 경계](design/architecture.md)를 봅니다.

## 홈에서 먼저 볼 정보

아래 표는 연결한 기준/실행 기록의 요약이며 요구사항을 새로 정하지 않습니다. 홈은 제품 구현 범위, 열린 PR, 현재 결정 요청, 검증 결과를 구분합니다. 열린 PR은 실제 작업자 실행을 인증하지 않습니다. 아래 결정 요청은 배포 문서 시점이며, 뒤의 미결 기준 전체를 즉시 승인 요청으로 표시하지 않습니다.

<!-- system-status: home -->
| ID | 내용 | 근거 |
|---|---|---|
| vision | 전자공시 기반 올인원 법인 조회 | docs/specs/query-types.md |
| milestone | 상장법인의 현금 조건 조회와 근거 포함 엑셀 | docs/specs/requirements.md |
| next | 현금 코드의 역할·의존성 경계를 정리하고 자동 검사로 유지합니다. 실제 전수·누락·보류 평가는 남습니다. | docs/work-state.md |

<!-- system-status: requests -->
| ID | 상태 | 요청 | 근거 |
|---|---|---|---|
| none | 없음 | 현재 추가 결정 요청은 없습니다. 승인한 법인 자체 표시 기준을 반영 중입니다. | docs/work-state.md |

<!-- system-status: assurance -->
| ID | 구분 | 상태 | 확인 범위 | 근거 |
|---|---|---|---|---|
| read-tool | 읽기 도구 격리 | 확인됨 | 컨테이너 원문 읽기·루트/입력 쓰기 차단·호스트 시험 자료 미노출·외부 연결 실패를 확인했습니다. | docs/guides/reader-isolation.md |
| agent-tools | 전체 해석 에이전트 권한 | 막힘 | 현재 Cloud 세션의 호출 도구에는 하위 에이전트별 권한 인자가 없습니다. 읽기 도구 외의 도구를 막는 호스트 연결은 미완료입니다. | docs/guides/native-subagents.md |
| cash-e2e | 전수 현금 조회 | 일부 확인 | 전체 명부와 소수 법인 연결을 확인했습니다. 전수 금액·누락·보류·최종 엑셀 검증은 남아 있습니다. | docs/evaluations/universe-cash-live-2026.md |

## 처리 흐름 지도

아래 지도는 먼저 구현한 현금 조회 경로입니다. 올인원 전체 조회 유형과 각 유형의 미결 기준은 [조회 유형 명세](specs/query-types.md)를 봅니다. 현금 조회 한 건이 사용자의 조건에서 엑셀 결과까지 가는 단계입니다. 초록은 구현, 노랑은 일부 구현, 회색 점선은 미구현입니다.

```mermaid
flowchart LR
    A[조회 조건 입력] --> B[법인·공시 찾기]
    B --> C[원문 수집]
    C --> D[현금 행·열 추출]
    D --> E[단위 정규화]
    E --> F[계약 검증]
    F --> G[합계·차이 판정]
    G --> H[조건 비교]
    H --> I[엑셀 결과]

    classDef done fill:#d1fae5,stroke:#059669,color:#064e3b
    classDef partial fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef todo fill:#f3f4f6,stroke:#9ca3af,color:#374151,stroke-dasharray:4
    class E,F done
    class A,B,C,D,H,I partial
    class G todo
```

## 단계별 상태와 근거

"일부"는 해당 단계의 제한된 역할·사례만 처리할 수 있다는 뜻입니다. 구현이라고 표시해도 실제 공시 전반에서 정확하다는 뜻은 아닙니다. 현금 추출의 개발용 사례 범위는 D 단계와 연결 문서를 확인합니다.

<!-- system-status: stages -->
| ID | 단계 | 상태 | 근거 | 아직 없는 것 |
|---|---|---|---|---|
| A | 조회 조건 입력 | 일부 | [확정 조건 실행 연결](specs/intake-cash-execution.md), src/dartness/cash/workflows/intake.py, tests/test_intake_cash_execution.py,  [자연어 조건 확인](specs/query-intake.md), src/dartness/query_intake.py, tests/test_query_intake.py,  [공통 계약 v1](specs/common-query-contract.md), src/dartness/query_contract.py, tests/test_query_contract.py, src/dartness/disclosure_candidate.py, tests/test_disclosure_candidate.py | [저장 현금 원문 요청 연결](specs/cash-report-slice.md#report-candidates), src/dartness/cash/workflows/snapshot.py, tests/test_cash_snapshot.py. 실제 기간 후보와 요청 날짜 선택·현금 조건/출력 연결 지원. 사건 기간·사용자 외부 입력·전수 실행은 미완료 |
| B | 법인·공시 찾기 | 일부 | src/dartness/disclosures/listing.py, tests/test_disclosure_list.py, [목록 수집 계약](specs/disclosure-list.md), src/dartness/companies/universe.py, tests/test_listed_universe.py, [상장법인 연결](specs/listed-universe.md), [정정 근거 계약](specs/correction-evidence.md), src/dartness/correction_evidence.py, tests/test_correction_evidence.py, [현금 셀 비교](specs/correction-cash-comparison.md), src/dartness/correction_cash.py, tests/test_correction_cash.py | OpenDART 현재 등록/기업개황 모집단과 공시 연결 구현. [실제 전체 연결](guides/listed-live-check.md) 4,029회 호출·2,770개 법인·365건 공시 확인. 원천 갱신 지연은 검증하지 않습니다. 준비된 원본·정정 근거 메타데이터 대조 구현. 준비된 현금 두 셀의 범위/출처/원화 비교 구현. [저장 원문 기간 후보](specs/cash-report-slice.md#report-candidates), src/dartness/cash/extraction/candidates.py에서 지원 현금 셀·기간·단위 근거 연결. [실제 웹 근거 관측](specs/correction-evidence.md#viewer-observation), src/dartness/correction_observation.py에서 본문 관계/정정표 읽기 연결. [전체 XML/셀 바인딩](specs/correction-evidence.md#native-binding), src/dartness/correction_binding.py에서 지원 원문을 기존 관계/비교에 연결. [지정 이력의 최신 유효 현금 자료 선택](specs/latest-cash-source.md)은 지원 정기보고서 범위에서 연결. 범용 보고서 의미/전수 이력/첨부·철회·다중 정정은 미완료 |
| C | 원문 수집 | 일부 | [같은 실행 저장·재개](specs/cash-checkpoint.md), src/dartness/cash/checkpoint.py, tests/test_cash_checkpoint.py,  [지정 공시 실행](specs/cash-report-slice.md), src/dartness/disclosures/section.py, src/dartness/cash_report.py, tests/test_cash_report.py, src/dartness/dart_smoke.py, tests/test_dart_smoke.py, [수집 검사](guides/dart-live-check.md) | 수동 1건/평가용 여러 법인 수집 경로가 있음. [지정 공시 실행](specs/cash-report-slice.md)에서 명시적 구역 선정 연결 중. 제품 전수 원문 수집·캐시는 미완료 |
| D | 현금 행·열 추출 | 일부 | [공식 API 현금](specs/cash-financial-api.md), src/dartness/cash/workflows/financial_api.py, tests/test_cash_financial_api.py, src/dartness/cash/extraction/table.py, src/dartness/account_label.py, tests/test_cash_table.py, [선택형 해석 경계](specs/interpretation-boundary.md), src/dartness/cash/verification/interpretation.py, tests/test_cash_interpretation.py, [저장 응답 재생](specs/cash-report-slice.md), tests/test_recorded_cash_replay.py, [지원 범위](specs/cash-table-extraction.md), [첫 평가](evaluations/cash-table-dart-2025.md), [두 번째 평가](evaluations/cash-table-dart-2025-second.md), [세 번째 평가](evaluations/cash-table-dart-2025-third.md) | 선정된 단순 재무상태표 구간만 지원(KIND HTML과 DART 원문 XML). 개발용 사례는 헬릭스미스와 DART 2025 6개 법인. 검증용 5개 법인 9건에서 틀린 금액 0, 8건 정답. 그 뒤 계정명 앞 목차 기호를 떼고 비교해 대한약품 1건은 개발용. 12월이 아닌 결산 3곳 5건은 정답대로 모두 확인 필요(현금및예치금·엔화). [저장 원문의 기간 후보](specs/cash-report-slice.md#report-candidates)와 요청 날짜 연결 구현. 원화 공시 12월이 아닌 결산 법인의 값 추출, 외화 공시 처리, 금융업 현금 기준, 범용 절 자동 선정·주석 추출·실제 모델 실행기/격리/해석 정확도 평가 |
| E | 단위 정규화 | 구현 | src/dartness/amounts.py, tests/test_amounts.py, [금액 단위 처리](specs/amounts.md) | 대시·괄호 음수 등 지원하지 않는 표기 |
| F | 계약 검증 | 구현 | src/dartness/cash/contract.py, tests/test_cash_contract.py, [현금 계약](specs/cash-query-contract.md) | 외부 JSON 입력, 근거의 사실 확인 |
| G | 합계·차이 판정 | 미구현 | [정확성과 근거](specs/requirements.md#accuracy) | 자동 차이 판정. 표시 기준만 합의됨 |
| H | 조건 비교 | 일부 | [지정 공시 실행](specs/cash-report-slice.md), src/dartness/cash_report.py, tests/test_cash_report.py | 지정 공시와 [지정 이력의 최신 유효 자료](specs/latest-cash-source.md)의 정확한 원화 하한을 비교합니다. [저장 파일 실행](specs/cash-bundle-runner.md)으로 연결하며 전수·모든 정정 유형·제품 전체 결과는 미완료 |
| I | 엑셀 결과 | 일부 | [결과물 예시](specs/output-example.md), [지정 공시 실행](specs/cash-report-slice.md), src/dartness/cash/workbook.py, tests/test_cash_workbook.py | 지정 공시/제공 원문 내 선택의 세 열 엑셀·표 구간 링크·원문 메모·요청/실제 날짜·이전 자료 표시 지원. [저장 파일 실행](specs/cash-bundle-runner.md)에서 검증된 지정 이력의 선택 결과까지 JSON/엑셀로 연결. 제품 전수 엑셀·모든 정정 유형은 미완료 |

## 지금 · 다음 · 나중

**지금**은 현재 도달한 구현 범위입니다. 열린 후속 작업은 [작업 상태](work-state.md)에서 확인합니다. M1 현금 조회 우선과 단일 법인 연결은 사용자와 정했습니다. 세부 구현 순서는 기존 위임 범위의 계획이며 미결 요구사항은 자동 확정하지 않습니다.

<!-- system-status: next -->
| 구분 | 작업 | 상태 |
|---|---|---|
| 지금 | [분할 전달·새 사례 평가](evaluations/native-source-evaluation-2026.md) | 원문 잘림 후 분할/외부 해시·조각별 검사를 추가. LG 신규 한 건 금액 일치·재사용 유화 다른 계정 확정 거절. 현재 쓰기 가능 확인, 격리 구현은 미완료 |
| 지금 | [네이티브 서브에이전트 연결](guides/native-subagents.md) | 고정 입력·응답 검사와 실제 Codex 개발용 한 쌍 확인. 별도 API 없음. 권한 격리·신규 원문 정확도·자동 실행은 미검증/미구현 |
| 지금 | [코드·에이전트 해석 경계](specs/interpretation-boundary.md) | 선택형 현금 원문 연결·원문 선택/세션/기간/단위 거절 검사. 기본 자동 모델 호출 없음. 실제 모델 격리·정확도 평가 미완료 |
| 지금 | M1 상장법인 현금 조건 조회와 근거 포함 엑셀 | 사용자 입력 금액·세 시장 전수·기존 정책 유지. [첫 실행 계약](specs/cash-report-slice.md)에 상위 Milestone 연결 |
| 지금 | 지정 공시 한 건의 원문에서 조건 비교·결과 파일 연결 | 이슈 #92, PR #93. 명시적 지원 구역 선정·기존 추출/검증·세 열 엑셀과 근거 JSON 연결. 전수·최신본 선정 완료가 아닌 중간 체크포인트 |
| 지금 | 실제 원문 후보 생성·기준일 자료 선택 연결(이슈 #94 / PR #100) | 지원 저장 사업보고서의 실제 기간/현금 근거를 공통 계약에 연결. 미확인 범위/정정·읽기 실패는 보류하며 전수 자격은 아님 |
| 지금 | 실제 본문 관계·정정표 관측(이슈 #101 / PR #102) | 양쪽 본문 목록과 정정표를 직접 읽고 응답 해시/관측 시각 보존. 후속 PR #106~#107에서 지원 범위의 선택/추가 검증을 연결해 이슈 #101 완료 근거를 기록 |
| 지금 | 전체 원문·현금 셀 바인딩(이슈 #101 / PR #104) | 실제 두 제출서류의 기간·정정표·셀을 웹 관측 및 기존 검증에 연결. 이 바인딩은 비교를 담당하며 최신본 선택은 후속 최신 실행에서 담당 |
| 지금 | [최신 유효 현금 자료 선택](specs/latest-cash-source.md)(이슈 #101 / PR #106) | 이력 원시 응답·전체 원문·당기/비교열·본문 관계를 대조해 선택. 지정 이력의 지원 정기보고서 범위이며 전수·미지원 첨부/철회/다중 정정은 미완료 |
| 지금 | [저장 수집 파일에서 조회·엑셀 재현](specs/cash-bundle-runner.md)(이슈 #108 / PR #109) | 원시 응답·ZIP/멤버·경로 검증 후 기존 선택/JSON/엑셀 연결. API/웹 미호출·단일 법인 개발자 경로이며 전수는 아님 |
| 지금 | [준비된 모집단의 일괄 현금 조회·통합 엑셀](specs/cash-survey.md)(이슈 #110 / PR #111) | 모든 대상을 유지하고 미처리/확인 필요를 별도 집계. 충족 법인만 통합 출력, 확인 내역은 옵션. 실제 전수 원문 확보/전체 E2E는 미완료 |
| 다음 | 근거 포함 엑셀과 독립 E2E 평가 | 출력 상세·수용 기준·의존성의 실제 미결만 논의. 한 법인 성공만으로 M1 완료 아님 |
| 나중 | 나머지 네 조회 유형의 Milestone·미결 기준·실행 범위 구체화 | 제안 |
| 나중 | 금융업 현금 기준 (이슈 #57) | 지금은 확인 필요 유지로 사용자 결정, 필요해지면 현금흐름표 기말 현금 검토 |
| 나중 | 외화 공시 현금 조회 방식, 원화 공시 12월이 아닌 결산 법인의 값 추출 확인 (이슈 #67) | 보류. 문제가 생기면 다루기로 사용자 결정 |
| 나중 | PR마다 LLM이 문서와 코드를 대조하는 참고 리뷰 | 보류. API 키·비용 결정 필요 |

## 답을 기다리는 결정

아래는 요구사항에서 아직 정하지 않은 항목입니다. 원본은 [아직 정하지 않은 것](specs/requirements.md)과 [현금 계약](specs/cash-query-contract.md)입니다.

<!-- system-status: decisions -->
| 결정 | 영향받는 단계 |
|---|---|
| 동일 제출일 순서 불명·첨부/철회 등 미지원 관계의 구체 처리 | B, C |
| 사건 기간 경계와 유형별 조회 대상 | A, D |
| 반올림 허용 범위 | G |
| 엑셀 열과 메모 배치 | I |
| 원문·내부 기록의 저장 방식과 보관 기간 | C |

## 규칙별 검사 현황

[정합성 검토](consistency.md)에 정의한 규칙과 그 규칙을 확인하는 검사입니다. 검사는 계약·변환 단계에서 잘못된 대체를 막는지 확인합니다. 선정된 단순 구간의 추출(D)도 검사하지만 전체 보고서·다른 법인 서식의 정확성을 증명하지는 않습니다.

<!-- system-status: rules -->
| 규칙 | 내용 | 검사 위치 |
|---|---|---|
| AMOUNT-001 | 단위를 확인할 수 없는 금액은 확인 필요 | [금액 예시](specs/amounts.md), tests/test_amounts.py |
| CASH-001 | 별도·개별 미확인 시 연결 금액으로 대체 금지 | [현금 예시](specs/cash-query-contract.md#examples), tests/test_cash_contract.py |
| CASH-002 | 확인 불가 금액을 0원으로 대체 금지 | [현금 예시](specs/cash-query-contract.md#examples), tests/test_cash_contract.py |
| CASH-003 | 실제 자료 날짜 혼동 금지·허용된 이전 자료는 요청/실제 날짜 표시 | [현금 예시](specs/cash-query-contract.md#examples), tests/test_cash_contract.py, [날짜 예시](specs/common-query-contract.md), tests/test_query_contract.py |
| ARCH-001 | 계약·결과·근거 타입에서 실행 구현 참조 금지 | [규칙](consistency.md#arch-001), tests/test_cash_architecture.py |
| ARCH-002 | 공통 공시·법인에서 현금 업무 참조 금지 | [규칙](consistency.md#arch-002), tests/test_cash_architecture.py |
| ARCH-003 | 추출·검증에서 조회 흐름·구체 IO 참조 금지 | [규칙](consistency.md#arch-003), tests/test_cash_architecture.py |

## 개발 기반

| 항목 | 상태 | 근거 |
|---|---|---|
| 코드 검사(린트·타입·테스트) | 필수 CI | .github/workflows/code.yml |
| 문서 빌드 | 필수 CI | .github/workflows/docs.yml |
| 문서 경로·규칙·예시 연결 검사 | pytest 안에서 실행 | tests/test_docs_consistency.py |
| 관리 화면 | 배포됨, docs의 배포 기준 상태와 최신 GitHub 조회/대체 자료 표시 | [관리 화면](design/management-screen.md) |

## 이 문서를 갱신할 때

단계의 상태가 바뀌는 PR에서 지도와 표를 함께 고칩니다. tests/test_docs_consistency.py가 지도의 색과 표의 상태가 같은지, 정의된 규칙이 모두 규칙 현황에 있는지, 근거 파일이 실제로 있는지 확인합니다. 상태 판단 자체가 맞는지는 확인하지 못하므로 PR에서 근거를 적습니다.

이 문서는 관리 화면의 시스템 상태 데이터 원본이기도 합니다. 원본을 고친 뒤 dashboard에서 `npm run docs:generate`를 실행해 생성 파일을 함께 커밋합니다. 필수 CI의 `npm run docs:check`가 생성물 불일치를 실패로 처리합니다. [화면 동기화 범위와 한계](design/management-screen.md)를 확인합니다.
