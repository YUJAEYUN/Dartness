# Python 코드 구조

상태: 2026-12-07 사용자가 승인한 역할별 구조입니다. 핵심 계약·추출·검증·조회 흐름을 구분하며 새 프레임워크·의존성·플러그인 엔진은 추가하지 않습니다. 기존 실행 명령과 금융 판정은 유지합니다.

## 먼저 찾을 곳

에이전트와 사람은 작업 목적에서 시작 파일을 찾고, 관련 명세와 테스트를 함께 읽습니다. 아래 표가 코드 탐색의 기준 지도이며 폴더별 안내는 이 문서로 연결합니다.

| 바꾸려는 것 | 시작 파일 | 먼저 읽을 명세 | 주요 테스트 |
|---|---|---|---|
| 채무증권 발행과 주관 이력 | src/dartness/debt/ 안에서 model.py는 입력 검사, schema.sql은 제약, store.py는 묶음 저장 | [발행 이력](../specs/debt-issuance.md) | tests/debt/test_issue_store.py |
| 현금 값·범위·결과 구조 | src/dartness/cash/contract.py, src/dartness/cash/result.py, src/dartness/cash/evidence.py | [현금 계약](../specs/cash-query-contract.md) | tests/test_cash_contract.py |
| 현금 표·셀에서 값 읽기 | src/dartness/cash/extraction/table.py, src/dartness/cash/extraction/source_cells.py | [표 추출](../specs/cash-table-extraction.md) | tests/test_cash_table.py, tests/test_cash_cell_review.py |
| 최신 공시와 정정 선택 | src/dartness/cash/workflows/filing_selection.py, src/dartness/cash/workflows/latest.py | [공시 선택](../specs/latest-cash-source.md#filing-selection) | tests/test_cash_filing_selection.py |
| 저장한 XBRL 읽기 | src/dartness/disclosures/xbrl.py, src/dartness/disclosures/local_tools.py | [공통 금액 조회](../specs/filing-tools.md#xbrl) | tests/test_xbrl_facts.py, tests/test_filing_xbrl.py |
| 보류한 현금 잔액 조사 | src/dartness/cash/workflows/investigation.py, src/dartness/cash/extraction/xbrl.py, src/dartness/cash/verification/flow_history.py | [잔액과 이전 분기 대조](../specs/cash-cell-review.md#held-investigation) | tests/test_cash_investigation.py, tests/test_cash_investigation_guards.py, tests/test_cash_flow_history.py, tests/test_cash_filing_regressions.py |
| 공식 API 응답 해석 | src/dartness/cash/extraction/financial_payload.py | [재무 API](../specs/cash-financial-api.md) | tests/test_cash_financial_api.py |
| 지정 공시 처리·API/원문 분기 | src/dartness/cash/workflows/report.py, src/dartness/cash/workflows/financial_api.py | [지정 공시](../specs/cash-report-slice.md), [재무 API](../specs/cash-financial-api.md) | tests/test_cash_report.py, tests/test_cash_financial_api.py |
| 원문·API·뷰어 금액 대조 | src/dartness/cash/verification/viewer.py, src/dartness/cash/verification/viewer_result.py | [금액 충돌](../specs/cash-financial-api.md) | tests/test_viewer_path_regression.py, tests/test_viewer_result.py |
| 조회 중 부모에게 원문 검토 요청 | src/dartness/native_cash_review.py, src/dartness/universe_cash_runner.py | [역할별 입력과 응답](../specs/cash-cell-review.md#native-parent) | tests/test_native_cash_review.py, tests/test_native_cash_runner.py, tests/test_cash_review_command.py |
| 에이전트 근거 선택 검사 | src/dartness/cash/verification/cell_review.py, src/dartness/cash/verification/interpretation.py | [셀 검토](../specs/cash-cell-review.md) | tests/test_cash_cell_review.py |
| 최신 자료·일괄 조회 | src/dartness/cash/workflows/latest.py, src/dartness/cash/workflows/survey.py | [최신 공시](../specs/latest-cash-source.md), [일괄 조회](../specs/cash-survey.md) | tests/test_latest_cash.py, tests/test_cash_survey.py |
| 확정 조건·전수 수집 연결 | src/dartness/cash/workflows/intake.py, src/dartness/cash/workflows/universe.py | [실행 연결](../specs/intake-cash-execution.md), [전수 실행](../specs/universe-cash-run.md) | tests/test_intake_cash_execution.py, tests/test_universe_cash.py |
| 저장 자료 읽기·재개 | src/dartness/cash/workflows/bundle.py, src/dartness/cash/checkpoint.py | [저장 실행](../specs/cash-bundle-runner.md), [재개](../specs/cash-checkpoint.md) | tests/test_collection_bundle.py, tests/test_cash_checkpoint.py |
| 고객 엑셀 | src/dartness/cash/workbook.py | [출력](../specs/output-example.md) | tests/test_cash_workbook.py, tests/test_api_workbook_source_units.py |
| 공시 도구 목록·원문 검색·위치 재검증 | src/dartness/filing_tools.py, src/dartness/disclosures/local_tools.py, src/dartness/disclosures/filing_search.py | [검색 범위](../specs/filing-tools.md#search) | tests/test_filing_search.py |
| 공시 목록 수집·저장 검증 | src/dartness/disclosures/collection.py, src/dartness/disclosures/bundle.py | [목록 수집](../specs/filing-tools.md) | tests/test_collection_bundle.py, tests/test_universe_cash.py |
| 현금 보고서와 엑셀 대조 | `scripts/cash_workbook_verification.py`, `scripts/export_cash_run_review.py` | [전수 결과와 엑셀 확인](execution-observation.md#cash-run-review) | tests/test_assemble_cash_evaluation.py |
| 공통 DART 통신·응답 | src/dartness/disclosures/client.py, src/dartness/disclosures/responses.py, src/dartness/disclosures/viewer_client.py | [실제 연결](../guides/dart-live-check.md) | tests/test_dart_smoke.py, tests/test_provider_stop.py |

<a id="cash-workflow"></a>
## 현금 조회에서 문제가 생긴 단계 찾기

경로를 따로 적지 않은 구현 파일은 `src/dartness/cash/workflows/`에, 테스트 파일은 `tests/`에 있습니다.

| 확인할 상황 | 시작할 코드 | 함께 실행할 테스트 |
|---|---|---|
| 조건 질문이나 법인별 조회에서 엑셀 오류가 발생함 | `survey.py`의 `query_cash_survey`와 `src/dartness/cash/workbook.py`의 `write_cash_survey_workbook`을 구분해 확인 | `test_cash_without_excel.py`, `test_cash_survey.py` |
| 중단 직전의 요청 횟수나 저장한 원문 수가 다름 | `src/dartness/universe_cash_runner.py`의 `_RunRecorder`에서 요청과 저장 기록을, `_collect_confirmed`에서 재개 조건을 확인 | `test_checkpoint_runner.py`, `test_cash_execution_contract.py` |
| 소규모 조회의 재무 API 호출이 실패함 | `src/dartness/small_cash_e2e.py`의 `_collect_companies`에서 저장한 원문을, `_query_companies`에서 법인별 대조 순서를 확인 | `test_small_cash_e2e.py`, `test_cash_execution_contract.py` |
| 두 검수자가 같은 칸을 골라도 금액이 확정되지 않음 | `src/dartness/cash/verification/cell_review.py`의 `validate_cells`에서 계정, 열 제목, 기간, 단위와 금액 위치를 확인 | `test_cash_cell_review.py`, `test_cash_execution_contract.py` |
| 재개 후 같은 법인을 다시 요청하거나 중단 사유가 달라짐 | `universe.py`의 `collect_universe_cash`에서 대상 선택과 `_CashCollection`의 수집·저장 순서 확인 | `test_cash_checkpoint.py`, `test_cash_workflow_contract.py` |
| 다른 기간이나 다른 정정본을 선택함 | `latest.py`의 `_SourceSelection`과 `_validity`에서 날짜와 정정 관계 확인 | `test_latest_cash.py` |
| API와 원문의 값이 다르거나 응답이 없음 | `financial_api.py`의 `query_cash_financial_api`에서 원문 확인, API 응답, 금액 대조 순서 확인 | `test_cash_financial_api.py`, `test_cash_workflow_contract.py` |
| 한 법인의 결과가 빠지거나 처리 한도가 다름 | `survey.py`의 `query_cash_survey`에서 전체 명부를, `_query_company`에서 한 법인의 판정을 확인 | `test_cash_survey.py` |
| 결과를 합치거나 저장된 엑셀을 열 때 검증이 실패함 | `scripts/assemble_cash_evaluation.py`의 `_checked_row`에서 목록과 원문을, `scripts/cash_workbook_verification.py`에서 엑셀을 대조 | `test_assemble_cash_evaluation.py` |

`tests/test_cash_workflow_contract.py`는 세 법인의 합성 자료를 사용합니다. 통신 중단, 자료 없음, 다른 접수번호, 1원 차이와 처리 한도가 결과에 어떻게 남는지 확인합니다. 실제 공시별 금액은 [원문 대조 사례](../evaluations/new-cash-sources-2026.md)와 함께 확인합니다.

## 폴더와 책임

```text
src/dartness/
├── cash/
│   ├── contract.py           # 값·범위·재무 요청 설정
│   ├── result.py             # 공시/API 결과와 상태
│   ├── evidence.py           # 링크·셀 선택·검토 기록의 타입
│   ├── extraction/           # 받은 자료에서 값·기간·후보 읽기
│   │   ├── table.py
│   │   ├── source_cells.py
│   │   ├── financial_payload.py
│   │   └── candidates.py
│   ├── verification/         # 원문·뷰어·에이전트 선택 대조
│   │   ├── viewer.py
│   │   ├── viewer_result.py
│   │   ├── cell_review.py
│   │   └── interpretation.py
│   ├── workflows/            # 조회 순서·분기·여러 법인 연결
│   │   ├── report.py
│   │   ├── financial_api.py
│   │   ├── latest.py
│   │   ├── snapshot.py
│   │   ├── survey.py
│   │   ├── intake.py
│   │   ├── universe.py
│   │   └── bundle.py
│   ├── checkpoint.py         # 같은 실행의 원천·진행 저장/재개
│   └── workbook.py           # 엑셀 출력
├── disclosures/
│   ├── types.py              # 공통 공시 식별자·원문 구역·콜백 타입
│   ├── responses.py          # HTTP 없는 응답·상태·ZIP 검사
│   ├── client.py             # 공식 API HTTP 통신
│   ├── viewer.py             # HTTP 없는 목차·URL·페이지 검사
│   ├── viewer_client.py      # 공식 뷰어 HTTP 통신
│   ├── bundle.py             # 공통 저장 파일·이력·해시 검사
│   └── ...                   # 목록·원문·수집
├── interpretation_records.py # 에이전트 실행·검토 기록의 순수 타입
├── companies/                # 공통 법인 명부·기업개황
├── filing_tools.py           # 공시 목록·후보 검색과 선택한 원문 수집
├── dart_collect.py           # 평가용 공시·API 자료 수집
├── cash_report.py            # 지정 공시 CLI 진입점
├── cash_bundle_runner.py     # 저장 자료 CLI 진입점
└── universe_cash_runner.py   # 전수 수집 CLI 진입점
```

extraction은 입력으로 받은 bytes/text를 읽고 verification은 근거·금액·선택을 대조합니다. workflows는 호출 순서·대체 경로·자료 선택을 담당합니다. 별도의 조회 유형이 생기면 현금 패키지를 만능 추출기로 늘리는 대신 유형별 요구사항에 맞춥니다. 빈 미래 패키지나 만능 utils는 만들지 않습니다.

## 의존성 방향

아래 화살표는 실행 순서가 아닌 주요 import 방향입니다. 모든 구현을 완전한 클린 아키텍처로 전환했다는 뜻은 아닙니다.

```mermaid
flowchart TD
    A[기존 CLI 진입점] --> W[조회 흐름 workflows]
    A --> IO[공식 통신·파일·엑셀]
    W --> E[추출 extraction]
    W --> V[검증 verification]
    W --> IO
    E --> M[계약·결과·근거 타입]
    V --> M
    M --> S[공통 원문 타입·순수 검증]
    E --> S
    V --> S
    IO --> S
```

workflows는 기존 Fetch/구간 읽기 콜백을 활용합니다. 모든 함수에 새 인터페이스나 추상 클래스를 붙이지 않습니다. 저장·재개는 현금 실행 타입을 사용하며 조회 흐름과 구체 입출력의 완전한 분리는 후속 판단 대상입니다.

## 자동으로 지키는 경계

[세 가지 참조 규칙](../consistency.md#arch-001)은 tests/test_cash_architecture.py로 검사합니다. 직접·상대·패키지 멤버 별칭·함수 안의 정적 import와 간접 의존성까지 확인합니다. 검사기에 위반 예제를 넣어 실제로 거절하는 테스트도 함께 둡니다.

- 계약·결과·근거 타입은 추출·검증·조회 실행·통신·파일/출력 구현에 의존하지 않습니다.
- [공통 수집 코드와 두 수집 명령](../consistency.md#arch-002)은 현금 판정 패키지를 참조하지 않습니다. 공통 도구는 평가용 수집 명령에도 의존하지 않습니다.
- 추출·검증은 조회 흐름이나 구체 통신·파일 입출력 구현을 import하지 않습니다.

[조회와 엑셀 저장 분리](../consistency.md#arch-004)는 `tests/test_cash_without_excel.py`에서 실제 실행으로 확인합니다. `survey.py`의 기존 저장 함수는 호출 시에만 `cash/workbook.py`로 연결됩니다. 항상 엑셀을 만드는 `universe_cash_runner.py`와 `full_evaluation.py`는 시작할 때 작성기를 직접 불러옵니다.

기존 tests/test_package_boundaries.py의 재사용 패키지→지정 CLI 10개 역참조 금지와 tests/test_interpretation_architecture.py의 해석 경계도 유지합니다. AgentRole·AgentReceipt·InterpretationAudit는 interpretation_records.py로 분리하고 기존 interpretation.py에서 재노출합니다. 기존 순수 의존성 검사는 같은 표준 라이브러리 허용 범위를 두 파일 각각에 적용하며 새 기록 타입 모듈 참조만 연결합니다. 정적 검사이며 동적 import·콜백의 실제 행동·전체 에이전트 도구 권한을 통제하는 보안 경계는 아닙니다.

## 기존 명령과 검사 경로

python -m dartness.cash_report, python -m dartness.cash_bundle_runner, python -m dartness.universe_cash_runner 및 기존 수집 명령을 유지합니다. 문서화한 cash_report.inspect_cash_report와 dart_smoke/disclosures.client의 공통 통신 재노출도 유지합니다. 옛 내부 cash 모듈 전체에 호환 파일을 만들어 평평한 배치를 다시 복제하지 않습니다.

테스트 import/monkeypatch와 뮤테이션의 추출기 경로만 같은 구현의 새 위치로 맞춥니다. 뮤테이션 대상은 src/dartness/cash/extraction/table.py이며 검사 범위·기대값은 줄이지 않습니다. 금융 gold/fixture와 과거 실행의 원문·해시·JSON은 유지합니다. 과거 문서의 이동 전 파일은 당시 커밋 링크로 연결합니다.

## 원문 링크 검증의 공통 처리 {#viewer-result}

`cash.verification.viewer_result.attach_verified_viewer`가 단건과 여러 법인 조회에서 검증기 선택·금액 충돌·링크 실패와 보고서 동기화를 담당합니다. 호출부는 입력·통신·저장을 맡습니다. [금액 차이 처리](../specs/cash-report-slice.md#table-link)는 tests/test_viewer_path_regression.py와 tests/test_viewer_disagreement.py에서, 저장본을 합칠 때의 재검증은 tests/test_assembly_viewer_conflict.py에서 확인합니다.
