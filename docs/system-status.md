# 시스템 상태

상태: 2026-12-21 공시 목록 비교와 전수 확인 범위를 반영했습니다. 아래 단계 지도는 기존 현금 도구의 구현 범위이며 제품 전체나 모든 요청의 자동 수행 상태가 아닙니다.

이 문서는 Dartness가 처리 흐름의 어디까지 만들어졌는지, 다음에 무엇을 하는지 멀리서 보기 위한 곳입니다. 세션을 이어갈 때 읽는 [작업 상태](work-state.md)와 목적이 다릅니다. 기준 원본은 각 단계에 연결한 docs이며, 이 문서는 그 상태를 모아 보여줍니다. 개념적인 역할 구분은 [실행 매뉴얼과 시스템 구성도](design/architecture.md)를 봅니다.

[채무증권 발행 이력](specs/debt-issuance.md)은 검토한 발행 건과 주관사를 구분해 저장합니다. 현금 처리 지도와 별도로 [표본 대조](specs/debt-issuance.md#sample)를 확인할 수 있습니다.

<a id="system-map"></a>
## 시스템 지도

워크스페이스의 시스템 지도에서 아래 역할과 연결을 보여줍니다. 각 역할에서 구현 범위와 원본 근거를 확인할 수 있습니다. 특정 실행이 지나간 단계는 실행 경로에서 확인합니다.

<!-- system-status: architecture -->
| ID | 역할 | 상태 | 열 | 행 | 확인한 범위 | 근거 |
|---|---|---|---|---|---|---|
| runtime | 에이전트 런타임 | 일부 | 0 | 0 | Codex·Claude Code에서 기존 도구를 사용하는 구조입니다. Codex의 실제 서브에이전트 사례가 있고 전체 Cloud 도구 관측은 미연결입니다. | [실행 매뉴얼](design/architecture.md), [업무 수행 기준](specs/agent-work-contract.md), [실행 관측 범위](design/execution-observation.md) |
| collection | 공시 목록과 원문 | 구현 | 1 | 0 | 저장한 목록을 비교하고 선택한 접수번호의 원문을 받습니다. 저장된 원문에서 검색어·계정 코드의 위치를 찾아 다시 확인합니다. 보유 금액 판정은 따로 합니다. | [공시 도구 계약](specs/filing-tools.md), [수집과 판정 분리](consistency.md#arch-002), src/dartness/filing_tools.py, tests/disclosures/test_filing_tools.py, tests/architecture/test_cash_architecture.py |
| cash | 현금 확인 | 일부 | 2 | 0 | 최신 공시와 정정 관계를 확인하고, 사업연도가 확인된 공시는 재무 API로 대조합니다. 검토를 켜면 두 세션이 고른 금액 칸을 대조합니다. 두 표의 잔액이 다르면 보류하고, 요청에 따라 XBRL과 이전 분기 수치를 확인합니다. | [최신 자료 선택 계약](specs/latest-cash-source.md), [공시 구분 사례](specs/latest-cash-source.md#notice-check), [두 표의 잔액](specs/cash-query-contract.md#statement-comparison), [역할별 검토](specs/cash-cell-review.md#native-parent), [공시별 대조](specs/cash-financial-api.md#automatic-routing), [보류한 공시 조사](specs/cash-cell-review.md#held-investigation) |
| gates | 개발 검증 | 구현 | 0 | 1 | 명세·코드·테스트와 화면 생성물을 대조합니다. 코드 검사와 문서 검사를 병합 전에 실행합니다. | [CI 기준](guides/ci.md), .github/workflows/code.yml |
| trace | 실행 근거 | 일부 | 1 | 1 | 기록한 요청과 원문을 봅니다. 보관한 전수 결과에서 보류 이유와 공시 후보를 보고, 같은 엑셀인지 파일 해시로 확인할 수 있습니다. | [실행 기록](design/execution-observation.md), [전수 결과 확인 방법](design/execution-observation.md#cash-run-review) |
| result | 결과 파일 | 일부 | 2 | 1 | 지원 범위에서 현금 엑셀과 원문 근거를 제공합니다. 누락 없는 조회에서 한 곳이라도 판정하지 못하면 최종 파일 발행을 막습니다. | [전원 판정 조건](specs/universe-cash-run.md#complete-roster), [결과 예시](specs/output-example.md), [표본 조회](evaluations/small-cash-e2e-2026.md) |

<!-- system-status: architecture-links -->
| 출발 | 연결 |
|---|---|
| runtime | collection |
| collection | cash |
| cash | result |
| result | trace |
| gates | runtime |

## 목표·결정·검증 범위

아래 표는 제품 목표와 현재 결정·검증 범위의 요약입니다. 시스템 지도에서는 다음 확인 작업을 표시합니다. 최신 개발 작업과 CI 이력은 GitHub에서 확인합니다.

<!-- system-status: home -->
| ID | 내용 | 근거 |
|---|---|---|
| vision | 에이전트가 검증된 DART 도구를 조합하는 법인 정보 조사 | docs/specs/agent-work-contract.md |
| milestone | 첫 검증 사례: 상장법인 현금 조건 조회와 근거 포함 엑셀 | docs/specs/requirements.md |
| next | 실제 조사 요청에서 공시 도구를 조합해 필요한 원문과 근거에 도달하는지 확인합니다. | docs/work-state.md |

<!-- system-status: requests -->
| ID | 상태 | 요청 | 근거 |
|---|---|---|---|
| none | 없음 | 실제 요청에서 결과에 영향을 주는 조건이 빠졌을 때 확인합니다. | docs/work-state.md |

<!-- system-status: assurance -->
| ID | 구분 | 상태 | 확인 범위 | 근거 |
|---|---|---|---|---|
| read-tool | 읽기 도구 격리 | 확인됨 | 컨테이너 원문 읽기·루트/입력 쓰기 차단·호스트 시험 자료 미노출·외부 연결 실패를 확인했습니다. | docs/guides/reader-isolation.md |
| agent-tools | 전체 해석 에이전트 권한 | 막힘 | 현재 Cloud 세션의 호출 도구에는 하위 에이전트별 권한 인자가 없습니다. 읽기 도구 외의 도구를 막는 호스트 연결은 미완료입니다. | docs/guides/native-subagents.md |
| cash-e2e | 전수 현금 조회 | 일부 확인 | 12월 9일 상장법인 2,768곳을 처리하고 엑셀과 대조했습니다. 392곳은 금액 판정을 보류했습니다. 실제 사용자가 원문 금액을 쉽게 찾고 후보를 추릴 수 있었다고 답했습니다. | docs/work-state.md |

## 처리 흐름 지도

제품의 전체 작업 방식은 [업무 수행 기준](specs/agent-work-contract.md)을 따릅니다. 아래 지도는 먼저 구현한 현금 도구의 내부 경로입니다. 올인원 전체 조회 유형과 각 유형의 미결 기준은 [조회 유형 명세](specs/query-types.md)를 봅니다. 현금 조회 한 건이 사용자의 조건에서 엑셀 결과까지 가는 단계입니다. 초록은 구현, 노랑은 일부 구현, 회색 점선은 미구현입니다.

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
    class A,B,C,D,G,H,I partial
```

## 단계별 상태와 근거

"일부"는 해당 단계의 제한된 역할·사례만 처리할 수 있다는 뜻입니다. 구현이라고 표시해도 실제 공시 전반에서 정확하다는 뜻은 아닙니다. 현금 추출의 개발용 사례 범위는 D 단계와 연결 문서를 확인합니다.

<!-- system-status: stages -->
| ID | 단계 | 상태 | 근거 | 아직 없는 것 |
|---|---|---|---|---|
| A | 조회 조건 입력 | 일부 | [확정 조건 실행 연결](specs/intake-cash-execution.md), src/dartness/cash/workflows/intake.py, tests/cash/workflows/test_intake_cash_execution.py,  [자연어 조건 확인](specs/query-intake.md), src/dartness/query/intake.py, tests/query/test_query_intake.py,  [공통 계약 v1](specs/common-query-contract.md), src/dartness/query/contract.py, tests/query/test_query_contract.py, src/dartness/disclosures/candidate.py, tests/disclosures/test_disclosure_candidate.py | [저장 현금 원문 요청 연결](specs/cash-report-slice.md#report-candidates), src/dartness/cash/workflows/snapshot.py, tests/cash/workflows/test_cash_snapshot.py. 실제 기간 후보와 요청 날짜 선택·현금 조건/출력 연결 지원. 현금 전수 실행을 확인했습니다. 사건 기간과 다른 조회 유형의 자동 연결은 미완료입니다. |
| B | 법인·공시 찾기 | 일부 | src/dartness/disclosures/listing.py, tests/disclosures/test_disclosure_list.py, [목록 수집 계약](specs/disclosure-list.md), src/dartness/companies/universe.py, tests/companies/test_listed_universe.py, [상장법인 연결](specs/listed-universe.md), [정정 근거 계약](specs/correction-evidence.md), src/dartness/corrections/evidence.py, tests/corrections/test_correction_evidence.py, [현금 셀 비교](specs/correction-cash-comparison.md), src/dartness/cash/corrections/comparison.py, tests/cash/corrections/test_correction_cash.py | OpenDART 현재 등록/기업개황 모집단과 공시 연결 구현. [실제 전체 연결](guides/listed-live-check.md) 4,029회 호출·2,770개 법인·365건 공시 확인. 원천 갱신 지연은 검증하지 않습니다. 준비된 원본·정정 근거 메타데이터 대조 구현. 준비된 현금 두 셀의 범위/출처/원화 비교 구현. [저장 원문 기간 후보](specs/cash-report-slice.md#report-candidates), src/dartness/cash/extraction/candidates.py에서 지원 현금 셀·기간·단위 근거 연결. [실제 웹 근거 관측](specs/correction-evidence.md#viewer-observation), src/dartness/corrections/observation.py에서 본문 관계/정정표 읽기 연결. [전체 XML/셀 바인딩](specs/correction-evidence.md#native-binding), src/dartness/cash/corrections/binding.py에서 지원 원문을 기존 관계/비교에 연결. [지정 이력의 최신 유효 현금 자료 선택](specs/latest-cash-source.md)은 지원 정기보고서 범위에서 연결. 전수 조회에서 지원 정기보고서 이력을 처리했습니다. 모든 첨부·철회와 복수 정정의 의미를 판정할 수는 없습니다. |
| C | 원문 수집 | 일부 | [같은 실행 저장·재개](specs/cash-checkpoint.md), src/dartness/cash/checkpoint.py, tests/cash/test_cash_checkpoint.py,  [지정 공시 실행](specs/cash-report-slice.md), src/dartness/disclosures/section.py, src/dartness/cash_report.py, tests/cash/workflows/test_cash_report.py, src/dartness/dart_smoke.py, tests/disclosures/test_dart_smoke.py, [수집 검사](guides/dart-live-check.md) | 수동 1건/평가용 여러 법인 수집 경로가 있음. [지정 공시 실행](specs/cash-report-slice.md)에서 명시적 구역 선정 연결 중. 상장법인 전수 조회에서 관련 원문 수집과 중단 후 재개를 확인했습니다. 다른 날짜에 같은 명부를 이어 쓰지 않습니다. |
| D | 현금 행·열 추출 | 일부 | [공식 API 현금](specs/cash-financial-api.md), src/dartness/cash/workflows/financial_api.py, tests/cash/workflows/test_cash_financial_api.py, src/dartness/cash/extraction/table.py, src/dartness/finance/account_label.py, tests/cash/extraction/test_cash_table.py, [선택형 해석 경계](specs/interpretation-boundary.md), src/dartness/cash/verification/interpretation.py, tests/cash/verification/test_cash_interpretation.py, [저장 응답 재생](specs/cash-report-slice.md), tests/evaluation/test_recorded_cash_replay.py, [지원 범위](specs/cash-table-extraction.md), [첫 평가](evaluations/cash-table-dart-2025.md), [두 번째 평가](evaluations/cash-table-dart-2025-second.md), [세 번째 평가](evaluations/cash-table-dart-2025-third.md) | 선정된 재무상태표 구간(KIND HTML과 DART 원문 XML)과 [법인 자체 사업보고서 서식](specs/cash-table-extraction.md#standalone-annual-format)을 지원합니다. 개발용 사례는 헬릭스미스와 DART 2025 6개 법인. 검증용 5개 법인 9건에서 틀린 금액 0, 8건 정답. 그 뒤 계정명 앞 목차 기호를 떼고 비교해 대한약품 1건은 개발용. 12월이 아닌 결산 3곳 5건은 정답대로 모두 확인 필요(현금및예치금·엔화). [저장 원문의 기간 후보](specs/cash-report-slice.md#report-candidates)와 요청 날짜 연결 구현. [공시 원화 참고표와 기말환율 대조](specs/cash-query-contract.md#issuer-krw-reference)는 JTC에서 확인. 재무상태표에서 현금 계정 부재를 확인한 경우 [현금흐름표 기말 금액](specs/cash-table-extraction.md#closing-cash-flow)을 검증합니다. 모든 표와 주석의 자동 해석, 전체 세션 권한 제한은 미완료입니다. |
| E | 단위 정규화 | 구현 | src/dartness/finance/amounts.py, tests/finance/test_amounts.py, [금액 단위 처리](specs/amounts.md) | 대시·괄호 음수 등 지원하지 않는 표기 |
| F | 계약 검증 | 구현 | src/dartness/cash/contract.py, tests/cash/test_cash_contract.py, [현금 계약](specs/cash-query-contract.md) | 외부 JSON 입력, 근거의 사실 확인 |
| G | 합계·차이 판정 | 일부 | [정확성과 근거](specs/requirements.md#accuracy), [두 표 대조](specs/cash-query-contract.md#statement-comparison), [기말 산식과 이전 분기](specs/cash-cell-review.md#held-investigation), src/dartness/cash/verification/flow_history.py, tests/cash/verification/test_cash_flow_history.py | 현금흐름표의 표준 항목을 대조합니다. 모든 공시의 주석 합계·회사별 조정 항목은 자동 검증하지 않습니다. |
| H | 조건 비교 | 일부 | [지정 공시 실행](specs/cash-report-slice.md), src/dartness/cash_report.py, tests/cash/workflows/test_cash_report.py | 지정 공시와 [지정 이력의 최신 유효 자료](specs/latest-cash-source.md)의 정확한 원화 하한을 비교합니다. [저장 파일 실행](specs/cash-bundle-runner.md)과 상장법인 전수 결과에서 금액을 비교했습니다. 모든 정정 유형을 처리하지는 못합니다. |
| I | 엑셀 결과 | 일부 | [결과물 예시](specs/output-example.md), [지정 공시 실행](specs/cash-report-slice.md), src/dartness/cash/workbook.py, tests/cash/test_cash_workbook.py | 지정 공시/제공 원문 내 선택의 세 열 엑셀·표 구간 링크·원문 메모·요청/실제 날짜·이전 자료 표시 지원. [저장 파일 실행](specs/cash-bundle-runner.md)에서 검증된 지정 이력의 선택 결과까지 JSON/엑셀로 연결. 12월 9일 전수 엑셀 415행과 보완본 418행은 [검증 기록](design/architecture.md)에서 구분합니다. 모든 정정 유형을 처리하지는 못합니다. |

## 지금 · 다음 · 나중

현금 M1에서 명부 처리와 실사용 평가를 마쳤습니다. M2에서는 공시 변경분을 반영한 결과를 전체 재계산과 비교합니다.

<!-- system-status: next -->
| 구분 | 작업 | 상태 |
|---|---|---|
| 지금 | 공통 수집·현금 추출/대조·조건 비교·엑셀 도구 | 12월 9일 상장법인 2,768곳 처리와 중단 뒤 재개 확인. 모든 금액을 판정한 것은 아닙니다. |
| 지금 | [공시 목록과 원문 가져오기](guides/filing-tools.md) | 법인 코드·기간으로 목록을 조회하고, 선택한 접수번호의 ZIP·XML을 저장하는 도구 |
| 다음 | 실제 조사 요청에 공시 도구 사용 | 도구로 확인한 근거와 읽지 못한 사례 기록 |
| 다음 | 공시 변경 후 재조사 | [공시 목록 비교](specs/filing-tools.md#changes)로 고른 법인을 다시 확인하고 명부·기간 변화도 대조합니다. |
| 나중 | 검토 세션의 권한 제한 | #266에서 두 세션의 파일 접근과 외부 통신 제한을 확인합니다. |
| 나중 | 재무상태표와 현금흐름표 모두에서 금액을 확인하지 못한 경우, 검증 가능한 원화 참고표가 없는 외화, 미지원 관계 | 확인 필요로 기록. 새 사례에서 기준이 필요할 때 논의 |

## 아직 정하지 않은 기준

아래는 관련 업무에서 필요할 때 확인할 미결 기준입니다. 지금 모두 답해야 한다는 뜻은 아닙니다. 원본은 [아직 정하지 않은 것](specs/requirements.md)과 [현금 계약](specs/cash-query-contract.md)입니다.

<!-- system-status: decisions -->
| 결정 | 영향받는 단계 |
|---|---|
| 동일 제출일 순서 불명·첨부/철회 등 미지원 관계의 구체 처리 | B, C |
| 사건 기간 경계와 유형별 조회 대상 | A, D |
| 반올림 허용 범위 | G |
| 현금 이외 업무의 엑셀 열과 메모 배치 | I |
| 원문·내부 기록의 저장 방식과 보관 기간 | C |

## 규칙별 검사 현황

[정합성 검토](consistency.md)에 정의한 규칙과 그 규칙을 확인하는 검사입니다. 검사는 계약·변환 단계에서 잘못된 대체를 막는지 확인합니다. 선정된 단순 구간의 추출(D)도 검사하지만 전체 보고서·다른 법인 서식의 정확성을 증명하지는 않습니다.

<!-- system-status: rules -->
| 규칙 | 내용 | 검사 위치 |
|---|---|---|
| AMOUNT-001 | 단위를 확인할 수 없는 금액은 확인 필요 | [금액 예시](specs/amounts.md), tests/finance/test_amounts.py |
| CASH-001 | 별도·개별 미확인 시 연결 금액으로 대체 금지 | [현금 예시](specs/cash-query-contract.md#examples), tests/cash/test_cash_contract.py |
| CASH-002 | 확인 불가 금액을 0원으로 대체 금지 | [현금 예시](specs/cash-query-contract.md#examples), tests/cash/test_cash_contract.py |
| CASH-003 | 실제 자료 날짜 혼동 금지·허용된 이전 자료는 요청/실제 날짜 표시 | [현금 예시](specs/cash-query-contract.md#examples), tests/cash/test_cash_contract.py, [날짜 예시](specs/common-query-contract.md), tests/query/test_query_contract.py |
| ARCH-001 | 계약·결과·근거 타입에서 실행 구현 참조 금지 | [규칙](consistency.md#arch-001), tests/architecture/test_cash_architecture.py |
| ARCH-002 | 공시·법인 수집 코드와 두 수집 명령을 현금 판정에서 분리 | [규칙](consistency.md#arch-002), tests/architecture/test_cash_architecture.py |
| ARCH-003 | 추출·검증에서 조회 흐름·구체 IO 참조 금지 | [규칙](consistency.md#arch-003), tests/architecture/test_cash_architecture.py |
| ARCH-004 | 엑셀 도구 없이 조회 조건 확인과 법인별 현금 판정 | [규칙](consistency.md#arch-004), tests/architecture/test_cash_without_excel.py |

## 개발 기반

| 항목 | 상태 | 근거 |
|---|---|---|
| 코드 검사(린트·타입·테스트) | 필수 CI | .github/workflows/code.yml |
| 문서 빌드 | 필수 CI | .github/workflows/docs.yml |
| 문서 경로·규칙·예시 연결 검사 | pytest 안에서 실행 | tests/tooling/test_docs_consistency.py |
| 관리 화면 | 배포됨, docs의 배포 기준 상태와 최신 GitHub 조회/대체 자료 표시 | [관리 화면](design/management-screen.md) |

## 이 문서를 갱신할 때

단계의 상태가 바뀌는 PR에서 지도와 표를 함께 고칩니다. tests/tooling/test_docs_consistency.py가 지도의 색과 표의 상태가 같은지, 정의된 규칙이 모두 규칙 현황에 있는지, 근거 파일이 실제로 있는지 확인합니다. 상태 판단 자체가 맞는지는 확인하지 못하므로 PR에서 근거를 적습니다.

이 문서는 관리 화면의 시스템 상태 데이터 원본이기도 합니다. 원본을 고친 뒤 dashboard에서 `npm run docs:generate`를 실행해 생성 파일을 함께 커밋합니다. 필수 CI의 `npm run docs:check`가 생성물 불일치를 실패로 처리합니다. [화면 동기화 범위와 한계](design/management-screen.md)를 확인합니다.
