# Python 코드 구조

[업무별 파일 목록](python-files.md)에서 구현과 테스트를 나란히 볼 수 있습니다. 실행 명령을 찾을 때는 `src/dartness/` 바로 아래에서, 명령이 부르는 기능을 고칠 때는 해당 업무 폴더에서 시작합니다.

## 먼저 찾을 곳

에이전트와 사람은 작업 목적에서 시작 파일을 찾고, 관련 명세와 테스트를 함께 읽습니다. 아래 표가 코드 탐색의 기준 지도이며 폴더별 안내는 이 문서로 연결합니다.

| 바꾸려는 것 | 시작 파일 | 먼저 읽을 명세 | 주요 테스트 |
|---|---|---|---|
| 요청과 추가 질문 | src/dartness/query/intake.py, src/dartness/query/contract.py | [조건 확인](../specs/query-intake.md) | tests/query/test_query_intake.py |
| 계정명과 금액 단위 | src/dartness/finance/account_label.py, src/dartness/finance/amounts.py | [금액 변환](../specs/amounts.md) | tests/finance/test_amounts.py |
| 정정 근거와 현금 금액 비교 | src/dartness/corrections/evidence.py, src/dartness/cash/corrections/comparison.py | [정정 근거](../specs/correction-evidence.md) | tests/corrections/test_correction_evidence.py, tests/cash/corrections/test_correction_cash.py |
| 채무증권 발행과 주관 이력 | src/dartness/debt/ 안에서 model.py는 입력 검사, schema.sql은 제약, store.py는 묶음 저장 | [발행 이력](../specs/debt-issuance.md) | tests/debt/test_issue_store.py |
| 현금 값·범위·결과 구조 | src/dartness/cash/contract.py, src/dartness/cash/result.py, src/dartness/cash/evidence.py | [현금 계약](../specs/cash-query-contract.md) | tests/cash/test_cash_contract.py |
| 현금 표·셀에서 값 읽기 | src/dartness/cash/extraction/table.py, src/dartness/cash/extraction/source_cells.py | [표 추출](../specs/cash-table-extraction.md) | tests/cash/extraction/test_cash_table.py, tests/cash/verification/test_cash_cell_review.py |
| 최신 공시와 정정 선택 | src/dartness/cash/workflows/filing_selection.py, src/dartness/cash/workflows/latest.py | [공시 선택](../specs/latest-cash-source.md#filing-selection) | tests/cash/workflows/test_cash_filing_selection.py |
| 저장한 XBRL 읽기 | src/dartness/disclosures/xbrl.py, src/dartness/disclosures/local_tools.py | [공통 금액 조회](../specs/filing-tools.md#xbrl) | tests/disclosures/test_xbrl_facts.py, tests/disclosures/test_filing_xbrl.py |
| 보류한 현금 잔액 조사 | src/dartness/cash/workflows/investigation.py, src/dartness/cash/extraction/xbrl.py, src/dartness/cash/verification/flow_history.py | [잔액과 이전 분기 대조](../specs/cash-cell-review.md#held-investigation) | tests/cash/workflows/test_cash_investigation.py, tests/cash/workflows/test_cash_investigation_guards.py, tests/cash/verification/test_cash_flow_history.py, tests/cash/extraction/test_cash_filing_regressions.py |
| 공식 API 응답 해석 | src/dartness/cash/extraction/financial_payload.py | [재무 API](../specs/cash-financial-api.md) | tests/cash/workflows/test_cash_financial_api.py |
| 지정 공시 처리·API/원문 분기 | src/dartness/cash/workflows/report.py, src/dartness/cash/workflows/financial_api.py | [지정 공시](../specs/cash-report-slice.md), [재무 API](../specs/cash-financial-api.md) | tests/cash/workflows/test_cash_report.py, tests/cash/workflows/test_cash_financial_api.py |
| 원문·API·뷰어 금액 대조 | src/dartness/cash/verification/viewer.py, src/dartness/cash/verification/viewer_result.py | [금액 충돌](../specs/cash-financial-api.md) | tests/cash/verification/test_viewer_path_regression.py, tests/cash/verification/test_viewer_result.py |
| 조회 중 부모에게 원문 검토 요청 | src/dartness/review/native_cash_review.py, src/dartness/universe_cash_runner.py | [역할별 입력과 응답](../specs/cash-cell-review.md#native-parent) | tests/review/test_native_cash_review.py, tests/review/test_native_cash_runner.py, tests/review/test_cash_review_command.py |
| 에이전트 근거 선택 검사 | src/dartness/cash/verification/cell_review.py, src/dartness/cash/verification/interpretation.py | [셀 검토](../specs/cash-cell-review.md) | tests/cash/verification/test_cash_cell_review.py |
| 최신 자료·일괄 조회 | src/dartness/cash/workflows/latest.py, src/dartness/cash/workflows/survey.py | [최신 공시](../specs/latest-cash-source.md), [일괄 조회](../specs/cash-survey.md) | tests/cash/workflows/test_latest_cash.py, tests/cash/workflows/test_cash_survey.py |
| 확정 조건·전수 수집 연결 | src/dartness/cash/workflows/intake.py, src/dartness/cash/workflows/universe.py | [실행 연결](../specs/intake-cash-execution.md), [전수 실행](../specs/universe-cash-run.md) | tests/cash/workflows/test_intake_cash_execution.py, tests/cash/workflows/test_universe_cash.py |
| 저장 자료 읽기·재개 | src/dartness/cash/workflows/bundle.py, src/dartness/cash/checkpoint.py | [저장 실행](../specs/cash-bundle-runner.md), [재개](../specs/cash-checkpoint.md) | tests/cash/workflows/test_collection_bundle.py, tests/cash/test_cash_checkpoint.py |
| 고객 엑셀 | src/dartness/cash/workbook.py | [출력](../specs/output-example.md) | tests/cash/test_cash_workbook.py, tests/cash/test_api_workbook_source_units.py |
| 공시 도구 목록·원문 검색·위치 재검증 | src/dartness/filing_tools.py, src/dartness/disclosures/local_tools.py, src/dartness/disclosures/filing_search.py | [검색 범위](../specs/filing-tools.md#search) | tests/disclosures/test_filing_search.py |
| 공시 목록 수집·저장 검증 | src/dartness/disclosures/collection.py, src/dartness/disclosures/bundle.py | [목록 수집](../specs/filing-tools.md) | tests/cash/workflows/test_collection_bundle.py, tests/cash/workflows/test_universe_cash.py |
| 현금 보고서와 엑셀 대조 | `scripts/cash_workbook_verification.py`, `scripts/export_cash_run_review.py` | [전수 결과와 엑셀 확인](execution-observation.md#cash-run-review) | tests/evaluation/test_assemble_cash_evaluation.py |
| 공통 DART 통신·응답 | src/dartness/disclosures/client.py, src/dartness/disclosures/responses.py, src/dartness/disclosures/viewer_client.py | [실제 연결](../guides/dart-live-check.md) | tests/disclosures/test_dart_smoke.py, tests/cash/workflows/test_provider_stop.py |

<a id="cash-workflow"></a>
## 현금 조회에서 문제가 생긴 단계 찾기

경로를 따로 적지 않은 구현 파일은 `src/dartness/cash/workflows/`에, 테스트는 표에 적힌 전체 경로에서 찾을 수 있습니다.

| 확인할 상황 | 시작할 코드 | 함께 실행할 테스트 |
|---|---|---|
| 조건 질문이나 법인별 조회에서 엑셀 오류가 발생함 | `survey.py`의 `query_cash_survey`와 `src/dartness/cash/workbook.py`의 `write_cash_survey_workbook`을 구분해 확인 | `tests/architecture/test_cash_without_excel.py`, `tests/cash/workflows/test_cash_survey.py` |
| 중단 직전의 요청 횟수나 저장한 원문 수가 다름 | `src/dartness/universe_cash_runner.py`의 `_RunRecorder`에서 요청과 저장 기록을, `_collect_confirmed`에서 재개 조건을 확인 | `tests/cash/workflows/test_checkpoint_runner.py`, `tests/cash/workflows/test_cash_execution_contract.py` |
| 소규모 조회의 재무 API 호출이 실패함 | `src/dartness/small_cash_e2e.py`의 `_collect_companies`에서 저장한 원문을, `_query_companies`에서 법인별 대조 순서를 확인 | `tests/cash/workflows/test_small_cash_e2e.py`, `tests/cash/workflows/test_cash_execution_contract.py` |
| 두 검수자가 같은 칸을 골라도 금액이 확정되지 않음 | `src/dartness/cash/verification/cell_review.py`의 `validate_cells`에서 계정, 열 제목, 기간, 단위와 금액 위치를 확인 | `tests/cash/verification/test_cash_cell_review.py`, `tests/cash/workflows/test_cash_execution_contract.py` |
| 재개 후 같은 법인을 다시 요청하거나 중단 사유가 달라짐 | `universe.py`의 `collect_universe_cash`에서 대상 선택과 `_CashCollection`의 수집·저장 순서 확인 | `tests/cash/test_cash_checkpoint.py`, `tests/cash/workflows/test_cash_workflow_contract.py` |
| 다른 기간이나 다른 정정본을 선택함 | `latest.py`의 `_SourceSelection`과 `_validity`에서 날짜와 정정 관계 확인 | `tests/cash/workflows/test_latest_cash.py` |
| API와 원문의 값이 다르거나 응답이 없음 | `financial_api.py`의 `query_cash_financial_api`에서 원문 확인, API 응답, 금액 대조 순서 확인 | `tests/cash/workflows/test_cash_financial_api.py`, `tests/cash/workflows/test_cash_workflow_contract.py` |
| 한 법인의 결과가 빠지거나 처리 한도가 다름 | `survey.py`의 `query_cash_survey`에서 전체 명부를, `_query_company`에서 한 법인의 판정을 확인 | `tests/cash/workflows/test_cash_survey.py` |
| 결과를 합치거나 저장된 엑셀을 열 때 검증이 실패함 | `scripts/assemble_cash_evaluation.py`의 `_checked_row`에서 목록과 원문을, `scripts/cash_workbook_verification.py`에서 엑셀을 대조 | `tests/evaluation/test_assemble_cash_evaluation.py` |

`tests/cash/workflows/test_cash_workflow_contract.py`는 세 법인의 합성 자료를 사용합니다. 통신 중단, 자료 없음, 다른 접수번호, 1원 차이와 처리 한도가 결과에 어떻게 남는지 확인합니다. 실제 공시별 금액은 [원문 대조 사례](../evaluations/new-cash-sources-2026.md)와 함께 확인합니다.

## 폴더와 책임

```text
src/dartness/                    tests/
├── *.py       기존 실행 명령
├── query/     조건 확인          query/
├── companies/ 법인 명부          companies/
├── disclosures/ 공시 수집·검색    disclosures/
├── corrections/ 정정 근거        corrections/
├── finance/   금액·계정          finance/
├── cash/      현금 조회          cash/
│   ├── extraction/ 표 읽기       ├── extraction/
│   ├── verification/ 근거 대조   ├── verification/
│   ├── corrections/ 정정 대조    ├── corrections/
│   └── workflows/ 조회 순서      └── workflows/
├── debt/      채무증권 발행       debt/
├── review/    검토 자료 전달      review/
└── evaluation/ 평가 자료 재사용   evaluation/
```

테스트는 실패하면 어떤 업무를 고쳐야 할지를 기준으로 찾습니다. 예를 들어 정정 보고서의 관계를 검사하는 테스트는 `tests/corrections/`에, 그 정정으로 현금 판정이 달라지는지 확인하는 테스트는 `tests/cash/corrections/`에 있습니다. 여러 업무에서 사용하는 원문과 정답 자료는 `tests/fixtures/`에 그대로 둡니다. 구조 검사는 `tests/architecture/`, 개발 도구와 문서 검사는 `tests/tooling/`에 있습니다.

extraction은 입력으로 받은 bytes/text를 읽고 verification은 근거·금액·선택을 대조합니다. workflows는 호출 순서·대체 경로·자료 선택을 담당합니다. 별도의 조회 유형이 생기면 현금 패키지를 만능 추출기로 늘리는 대신 유형별 요구사항에 맞춥니다. 빈 미래 패키지나 만능 utils는 만들지 않습니다.

## 의존성 방향

아래 화살표는 실행 순서가 아닌 주요 import 방향입니다. 모든 구현을 완전한 클린 아키텍처로 전환했다는 뜻은 아닙니다.

```mermaid
flowchart TD
    A[실행 명령] --> W[현금 조회 순서]
    W --> C[현금 정정 대조]
    C --> R[공통 정정 근거]
    R --> S
    D[채무증권 발행 이력] --> S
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

[세 가지 참조 규칙](../consistency.md#arch-001)은 tests/architecture/test_cash_architecture.py로 검사합니다. 직접·상대·패키지 멤버 별칭·함수 안의 정적 import와 간접 의존성까지 확인합니다. 검사기에 위반 예제를 넣어 실제로 거절하는 테스트도 함께 둡니다.

- 계약·결과·근거 타입은 추출·검증·조회 실행·통신·파일/출력 구현에 의존하지 않습니다.
- [공통 수집 코드와 두 수집 명령](../consistency.md#arch-002)은 현금 판정 패키지를 참조하지 않습니다. 공통 도구는 평가용 수집 명령에도 의존하지 않습니다.
- 추출·검증은 조회 흐름이나 구체 통신·파일 입출력 구현을 import하지 않습니다.

[조회와 엑셀 저장 분리](../consistency.md#arch-004)는 `tests/architecture/test_cash_without_excel.py`에서 실제 실행으로 확인합니다. `survey.py`의 기존 저장 함수는 호출 시에만 `cash/workbook.py`로 연결됩니다. 항상 엑셀을 만드는 `universe_cash_runner.py`와 `full_evaluation.py`는 시작할 때 작성기를 직접 불러옵니다.

현금과 채무증권은 서로 불러오지 않습니다. 두 기능이 함께 쓰는 계정과 금액은 `finance/`에 둡니다. 공시 수집과 정정 관계 확인 등 공통 처리에서 특정 금융 업무를 불러오면 `tests/architecture/test_package_boundaries.py`가 어떤 파일을 거쳤는지 보여 줍니다. 에이전트 검토 응답과 자료 전달은 `tests/architecture/test_interpretation_architecture.py`에서 별도로 검사합니다. 정적 검사로 런타임 권한을 보장하지는 않습니다.

<a id="refresh-map"></a>
## 파일 목록 갱신

1. 파일을 추가하거나 옮긴 다음 커밋할 변경을 `git add`로 선택합니다.
2. `npm --prefix dashboard run hooks:install`로 기존 훅을 설치한 환경에서는 커밋 직전에 [업무별 목록](python-files.md)을 자동으로 갱신합니다. 지도나 생성기에 아직 선택하지 않은 수정이 있으면 그대로 두고 중단합니다.
3. 훅을 사용하지 않으면 `python -m scripts.python_map`으로 생성한 후 `git add docs/design/python-files.md`로 포함합니다. 로컬에서 `python -m scripts.python_map --check`로 비교할 수 있습니다.

생성기는 Git에 등록한 Python·SQL 경로만 읽습니다. 검사 자료나 개인 작업 폴더는 목록에 넣지 않습니다. 기존 CI의 `tests/tooling/test_python_map.py`가 이동과 삭제를 반영하지 않은 목록을 감지합니다. 이 페이지의 업무 설명과 명세 연결은 사람이 판단할 내용이라 해당 기능을 바꿀 때 함께 확인합니다.

## 기존 명령과 검사 경로

python -m dartness.cash_report, python -m dartness.cash_bundle_runner, python -m dartness.universe_cash_runner 및 기존 수집 명령을 유지합니다. 문서화한 cash_report.inspect_cash_report와 dart_smoke/disclosures.client의 공통 통신 재노출도 유지합니다. 옛 내부 cash 모듈 전체에 호환 파일을 만들어 평평한 배치를 다시 복제하지 않습니다.

기존 내부 모듈을 직접 불러오던 별도 스크립트는 [파일 목록](python-files.md)에서 새 경로를 확인하세요. 예를 들어 금액 변환은 `from dartness.finance.amounts import normalize_krw_amount`로 불러옵니다. 뮤테이션 대상은 `src/dartness/cash/extraction/table.py`이고 해당 테스트는 `tests/cash/extraction/test_cash_table.py`입니다. 과거 문서에서 현재 파일을 가리키는 경로는 이동한 위치로 연결합니다. 특정 커밋 링크와 당시의 측정값은 보존합니다.

## 원문 링크 검증의 공통 처리 {#viewer-result}

`cash.verification.viewer_result.attach_verified_viewer`가 단건과 여러 법인 조회에서 검증기 선택·금액 충돌·링크 실패와 보고서 동기화를 담당합니다. 호출부는 입력·통신·저장을 맡습니다. [금액 차이 처리](../specs/cash-report-slice.md#table-link)는 tests/cash/verification/test_viewer_path_regression.py와 tests/cash/verification/test_viewer_disagreement.py에서, 저장본을 합칠 때의 재검증은 tests/evaluation/test_assembly_viewer_conflict.py에서 확인합니다.
