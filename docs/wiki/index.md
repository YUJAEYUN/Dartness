# LLM 위키 진입점

이 페이지는 기준 문서를 찾아주는 지도입니다. 독립적인 규칙 원본이 아닙니다.

| 작업 | 먼저 읽을 문서 |
|---|---|
| 제품 방향·업무 수행·코드 보강 판단 | [업무 수행 기준](../specs/agent-work-contract.md), [실행 매뉴얼과 전수 검증 기록](../design/architecture.md). 런타임은 Codex/Claude Code, CLI는 도구 호출 방식. 현금은 검증 사례이며 임의 요청 자동 지원은 미완료 |
| 공시 변경과 전수 확인 | [저장한 목록 비교](../guides/filing-tools.md#changes) · [M1 전수 발행 검사](../specs/universe-cash-run.md#m1-release) · [명부를 다시 받지 않고 공시 목록 수집](../guides/filing-tools.md#market-window) · [명부 내 판정 검사](../specs/universe-cash-run.md#complete-roster) · [실행 방법](../guides/cash-checkpoint.md). 공시 변화만으로 전원 판정 여부를 알 수 없습니다. |
| 채무증권 발행·주관 관계 | [저장 기준과 표본 대조](../specs/debt-issuance.md), src/dartness/debt/, tests/debt/. 검토한 발행과 참여만 저장하며 인수액이나 현재 잔액을 추정하지 않음 |
| 코드 역할·의존성 경계 | [업무별 파일 목록](../design/python-files.md), [Python 탐색 지도](../design/python-layout.md), [자동 검사 규칙](../consistency.md#arch-001). cash/contract.py·result.py·evidence.py와 extraction/verification/workflows, tests/architecture/test_cash_architecture.py. 정적 import 검사와 실제 권한 격리를 구분 |
| 현금 조회 순서와 중단 시 결과 | [단계별 코드와 테스트](../design/python-layout.md#cash-workflow), [전수 실행](../specs/universe-cash-run.md), [저장과 재개](../specs/cash-checkpoint.md), [금액 칸 검증](../specs/cash-cell-review.md). tests/cash/workflows/test_cash_workflow_contract.py, tests/cash/workflows/test_cash_execution_contract.py |
| 원문 링크 검증·API 금액 충돌 공통화 | [코드 위치와 책임](../design/python-layout.md#viewer-result), [기존 금액 계약](../specs/cash-financial-api.md). cash/verification/viewer_result.py·cash_report.py·cash/workflows/survey.py, tests/cash/verification/test_viewer_path_regression.py·test_viewer_result.py. 두 경로의 검증 대상·오프라인·저장 범위 증명은 유지 |
| 제공기관 응답 중단·검증용 고정 상한 제거 | [실행 계약](../specs/universe-cash-run.md), [재개 기록](../specs/cash-checkpoint.md). cash/workflows/universe.py·intake.py·survey.py·checkpoint.py, disclosures/client.py·history.py·listing.py, tests/cash/workflows/test_provider_stop.py. 명시적null/양수 예산과 한도/인증/서버 원인·미처리·명부 미완성을 구분 |
| DART 호출 한도에서 다음 키로 전환 | [공시 수집 계약](../specs/filing-tools.md#api-key-failover)과 [현금 조회의 예산·저장 규칙](../specs/universe-cash-run.md#api-key-failover). OpenDART의 `020`에서만 전환하며 두 요청을 각각 계수 |
| 새 실제 현금 원문 대조·API 단위 메모 | [평가/독립 gold/수정 재생](../evaluations/new-cash-sources-2026.md), [API 계약](../specs/cash-financial-api.md). cash/workflows/financial_api.py·result.py·workbook.py, tests/cash/test_api_workbook_source_units.py. 실제 수집과 수정 오프라인 재생·전수 미완료를 구분 |
| 같은 현금 조사 저장·재개 | [원천/예산·날짜·해시 결합](../specs/cash-checkpoint.md), [재개 안내](../guides/cash-checkpoint.md). cash/checkpoint.py·universe.py·universe_cash_runner.py와 tests/cash/test_cash_checkpoint.py·test_checkpoint_runner.py. 같은 실행만 이어받으며 실제 원격/전수 평가와 구분 |
| 현금 조회 기준·엑셀·저장본 충돌 | [분할 결과 대조](../specs/universe-cash-run.md#full-market-cash-slices), [화면과 요약](../design/execution-observation.md#cash-run-review). scripts/cash_saved_result.py, tests/cash/verification/test_cash_statement_consistency.py·test_saved_cash_consistency.py·test_cash_assembly_conditions.py |
| 현금 결과와 공시가 어긋날 때 | [원문·화면 금액 차이](../specs/cash-report-slice.md#table-link), [표의 기간·단위](../specs/cash-table-extraction.md), [결과 파일 보호](../specs/cash-report-slice.md), [저장 결과 표시](../design/execution-observation.md#cash-report-review). tests/cash/workflows/test_latest_cash_conflicts.py·test_cash_result_integrity.py·test_assemble_cash_evaluation.py |
| 전체 상장법인 현금 검증 | [당일 명부와 배치 실행](../specs/universe-cash-run.md#full-market-cash-slices). cash/workflows/full_evaluation.py와 scripts/assemble_cash_evaluation.py. 같은 조건·코드·날짜와 명부 해시를 대조 |
| 확정 조건에서 현금 실행 | [연결 계약](../specs/intake-cash-execution.md), [실행 전 확인](../guides/intake-cash-execution.md). cash/workflows/intake.py·query_intake_cli.py와 tests/query/test_confirmed_cash_search.py. 확정 재무 기간과 실제 공시 검색 범위를 대조한 뒤 기존 실행기에 전달 |
| 공식 재무 API 현금 조회 | [지정 공시·원문 대조](../specs/cash-financial-api.md), [최신·분할 공시별 선택](../specs/cash-financial-api.md#automatic-routing). scripts/prepare_cash_filings.py, src/dartness/cash/workflows/financial_routing.py, tests/review/test_cash_automatic_routing.py. 충돌·중단과 [실행 범위](../evaluations/cash-cell-review-2026.md#per-filing-257) |
| 공통 통신과 현금 처리 | [처리/실행 분리와 호환 경로](../design/python-layout.md). src/dartness/disclosures/client.py, src/dartness/cash/workflows/report.py, tests/architecture/test_package_boundaries.py |
| Python 파일 위치 | [현재 구조·기존 실행 명령·후속](../design/python-layout.md). src/dartness/cash/, src/dartness/disclosures/, src/dartness/companies/. 기존CLI 유지·실행명령 역참조 검사, 모든 동적 의존성/권한 강제는 아님 |
| 법인 자체 일반 기준 | [승인한 범위와 대체 금지](../specs/cash-query-contract.md#own-basis). src/dartness/cash/workflows/universe.py, src/dartness/disclosures/section.py, tests/cash/extraction/test_corporate_own_basis.py. 수집 요청과 원문 확인을 구분하며 전수 한도는 유지 |
| 저장 해석 응답의 현금 실행 | [명시적 재생·오프라인 계약](../specs/cash-report-slice.md). src/dartness/subagent_handoff.py, src/dartness/cash_report.py, tests/evaluation/test_recorded_cash_replay.py. 코드 우선·작업 결합·금융 재검증, 실제 모델/권한 인증 아님 |
| 대시보드와 상태 의미 | [두 화면과 근거](../design/management-screen.md). dashboard/src/app/App.tsx와 dashboard/scripts/system-status.mjs. 실행 경로와 시스템 지도를 표시 |
| 저장한 현금 결과 검증 | [결과 가져오기와 엑셀 파일 확인](../design/execution-observation.md#cash-report-review). `cash-review.ts`의 금액·허용 기간·재무 범위 대조와 `ExecutionTrace.tsx`의 파일 확인 안내 |
| 컨테이너 읽기 도구 | [실행 경계·시각적 흐름](../guides/reader-isolation.md). src/dartness/review/reader_sandbox.py, scripts/reader_sandbox/reader.c. 도구 프로세스 격리와 전체 에이전트 격리를 구분 |
| 공시 읽기 에이전트 도구 제한 | [현재 Codex의 적용 가능 범위](../guides/native-subagents.md#reader-permissions), [실행 조사 근거](../evidence/native-reader-permissions-20261201.json). 현재 Work 개별 권한 인자 없음·CLI 초기화 실패. 실제 격리 미완료, 사용하지 않는 Claude 설정은 추가하지 않음 |
| 긴 원문·신규 사례·권한 반례 | [확대 평가](../evaluations/native-source-evaluation-2026.md), [분할 전달](../guides/native-subagents.md). src/dartness/subagent_handoff.py, tests/evaluation/test_native_source_evaluation.py. 새 법인 한 건/재사용 한 건/쓰기 가능 반례이며 일반 정확도·격리 완료가 아님 |
| 네이티브 서브에이전트 연결 | [전달·응답 검증 절차](../guides/native-subagents.md), [실제 Codex 한 쌍](../evaluations/native-subagents-2026.md). src/dartness/subagent_handoff.py, tests/review/test_subagent_handoff.py. 별도 API 없음, 파일 출처/권한 자동 인증 없음 |
| 코드·에이전트 해석 경계 | [입력·응답·실행 권한·신뢰 범위](../specs/interpretation-boundary.md). src/dartness/review/interpretation.py, src/dartness/cash/verification/interpretation.py. 기본 모델 호출 없음, 선택형 현금 연결이며 실제 모델 평가는 미완료 |
| 전체 명부와 두 법인의 실제 실행 평가 | [사전 기준·원문·단위·엑셀 대조](../evaluations/universe-cash-live-2026.md). 실행 46335338691은 고정 코드의 승인한 예산으로 수행하며 부분 검증과 전수/독립 평가를 구분 |
| 명부 동시 처리·공유 기록 | [명부 계약](../specs/listed-universe.md), [현금 실행](../specs/universe-cash-run.md), [속도 실험](../design/universe-speed-options.md). src/dartness/companies/profile_pool.py, tests/companies/test_profile_pool.py, tests/cash/workflows/test_universe_parallel_runner.py. 기본 순차/선택 2·4개, 전수 실행은 별도 |
| 현재 모집단에서 제한한 현금 수집 연결 | [개발자 입력·한도·범위 미확인·후속](../specs/universe-cash-run.md). src/dartness/cash/workflows/universe.py, src/dartness/universe_cash_runner.py, tests/cash/workflows/test_universe_cash.py, tests/cash/workflows/test_universe_cash_runner.py. 실제 대량 호출은 예산 확인 전이며 합성 검증/전수 완료를 구분 |
| 소수 원천 재사용·수집 재개 | [범위·시각/해시·실행 제한·비교](../evaluations/sample-source-reuse-2026.md). src/dartness/evaluation/sample_reuse.py, tests/evaluation/test_sample_reuse.py. 현재 기업개황/이력/본문은 재사용하지 않음 |
| 소수 법인 실제 수집 E2E | [조건·상한·실행 전 정답·결과](../evaluations/small-cash-e2e-2026.md). src/dartness/small_cash_e2e.py, tests/cash/workflows/test_small_cash_e2e.py. 실제 전수 명부를 만들거나 지원 범위를 확대하지 않는 수동 표본 검사 |
| 모집단 전체의 현금 조회·통합 출력 | [모집단 검증·법인별 상태·한도·통합 엑셀](../specs/cash-survey.md). [엑셀 없이 조회하는 경로](../consistency.md#arch-004). cash/workflows/survey.py, cash/workbook.py, tests/cash/workflows/test_cash_survey.py, tests/architecture/test_cash_without_excel.py. 받은 모든 대상을 유지하며 실제 전수 수집 완료가 아님 |
| 저장 수집 파일의 조회·출력 실행 | [산출물 로딩·재현 명령·파일 보호](../specs/cash-bundle-runner.md). src/dartness/disclosures/bundle.py, src/dartness/cash_bundle_runner.py, tests/cash/workflows/test_collection_bundle.py. 기본 실행은 로컬 파일만 읽고, 명시적 API 옵션은 재무 API를 요청하며 기존 최신 선택/엑셀을 재사용하는 개발자 경로이며 전수/최종 사용자 입력 형식이 아님 |
| 최신 공시 선택의 추가 법인 평가 | [동진쎄미켐 고정 구현 평가](../evaluations/latest-cash-dongjin-2026.md). 이력 26건/정기보고서 4개, 관련 요청 5개 일치. 코드 튜닝 없이 확인했고 전수·모든 정정 유형의 E2E는 아님 |
| 분기보고서 정정 관계 확인 | [최신 공시 선택 계약](../specs/latest-cash-source.md#same-day-quarterly-correction), [정정표 저장·재개](../specs/cash-checkpoint.md#same-day-quarterly-correction-resume). `cash/workflows/latest.py`, `cash/workflows/universe.py`, `cash/checkpoint.py`와 `tests/cash/corrections/test_universe_cash_correction.py`, `tests/cash/corrections/test_later_quarter.py`. 공식 한 쌍의 정정표 수집과 보관본 재검증이며 모든 정정 유형을 포함하지 않음 |
| 최신 현금 조회의 과거 첨부정정·첨부추가 | [최신 공시 선택 계약](../specs/latest-cash-source.md#older-attachments). `cash/workflows/latest.py`와 `tests/cash/workflows/test_latest_period_scope.py`. 명확히 이전 기간인 첨부는 이력에 보존하고 최신 기간 원문 선택에서만 제외 |
| 최신 공시 입력 거절 검사 | [합성 실패 사례·범위](../guides/testing.md#latest-source-guards). tests/cash/workflows/test_latest_cash_guards.py. 기존 계약의 보류 사유와 금액/선택 없음 확인 |
| 최신 관련 원문 우선 수집 | [사용자 승인·관련 기간·실제 원문 검증](../specs/latest-cash-source.md). cash/workflows/latest.py·universe.py·survey.py·checkpoint.py, tests/cash/workflows/test_latest_period_scope.py. 최신 모드만 우선 수집, 비교열은 전체 경로 복귀, 지정일은 유지 |
| 최신 현금 전수 조사에서 원문과 XBRL 대조 | [대상·판정·보류](../specs/universe-cash-run.md#xbrl-recheck), [첨부 변경](../specs/latest-cash-source.md#verified-attachments), [재개와 병합](../specs/cash-checkpoint.md#xbrl-recheck). cash/workflows/crosscheck.py, cash/extraction/own_flow.py, scripts/assemble_cash_evaluation.py |
| 공시 제목과 법인 자체 표의 서식 | [나머지 247곳 조사](../specs/latest-cash-source.md#notice-replay-247), `cash/workflows/filing_notices.py`, `disclosures/own_balance.py`와 [정정 한 쌍의 조건](../specs/latest-cash-source.md#same-day-quarterly-correction) |
| 연장 신고와 거래의 철회·정정 | [145곳 재조사](../specs/latest-cash-source.md#notice-replay-145), cash/workflows/filing_notices.py와 tests/cash/workflows/test_withdrawal_scope.py, [제목 구분 기준](../specs/latest-cash-source.md#filing-withdrawals), [저장 목록과 원문 대조](../specs/latest-cash-source.md#notice-check). cash/workflows/latest.py의 periodic_candidates와 tests/cash/workflows/test_cash_filing_notices.py, tests/cash/workflows/test_cash_notice_collection.py |
| 최신 유효 현금 공시 선택 | [이력 재검사·날짜/제출일 선택·관계·미지원 범위](../specs/latest-cash-source.md), [표지 날짜 검사](../specs/latest-cash-source.md#native-cover-dates). src/dartness/cash/workflows/latest.py, src/dartness/disclosures/history.py, tests/cash/workflows/test_latest_cash.py. 지정 이력의 지원 정기보고서 안의 선택이며 전수/모든 정정 유형 완료가 아님 |
| 저장 공시의 요청 기준일 선택 | [후보 생성·지원·보류와 실행](../specs/cash-report-slice.md#report-candidates). src/dartness/cash/extraction/candidates.py와 src/dartness/cash/workflows/snapshot.py가 실제 기간 열을 기존 날짜/후보 계약과 현금 실행에 연결합니다. tests/cash/workflows/test_cash_snapshot.py. 제공 원문 묶음 안의 선택이며 전수·최신 정정·별도/개별 자동 판정은 미완료 |
| M1 지정 공시 현금 실행 | [입력·지원 태그·범위·실패·검증](../specs/cash-report-slice.md). src/dartness/disclosures/section.py, src/dartness/cash_report.py, tests/cash/workflows/test_cash_report.py. 지정 공시 한 건의 구역 선정과 조건 비교. 상장법인 전수 처리·엑셀·실제 재개는 [전수 검증 기록](../design/architecture.md), 정정 범위는 [최신 공시](../specs/latest-cash-source.md) 참고 |
| 정정 전후 현금 셀 비교 | [출처·범위·두 값 비교와 한계](../specs/correction-cash-comparison.md). src/dartness/cash/corrections/comparison.py, tests/cash/corrections/test_correction_cash.py. 원화 현금 입력 비교이며 의미 추출·최신본 적용은 미구현 |
| 정정표의 병합과 줄바꿈, 결산 기간이 다른 두 표 | [정정표 대조](../specs/correction-evidence.md#errata-formats) · [기말 두 표](../specs/cash-table-extraction.md#fiscal-pair) · [재검사 범위](../briefings/0281-cash-corrections.md). tests/corrections/test_errata_row_groups.py, tests/cash/corrections/test_quarter_titles.py, tests/evaluation/test_cash_fiscal_periods.py |
| 정정표 날짜·보고서명 | [표기와 기간 대조](../specs/correction-evidence.md#errata-formats), [에스엘에스바이오와 20곳 재검증](../evaluations/cash-xbrl-2026.md#sls-correction). tests/cash/corrections/test_sls_cash_correction.py, tests/cash/corrections/test_errata_formats.py |
| 전체 XML 정정·현금 바인딩 | [범위·기간·해시·미확인 경계](../specs/correction-evidence.md#native-binding). src/dartness/disclosures/document.py, src/dartness/cash/corrections/binding.py, tests/cash/corrections/test_native_correction.py. 원문을 다시 읽어 기존 관계/셀 비교에 연결하며 최신 유효 버전 선택은 하지 않음 |
| 실제 정정 웹 근거 관측 | [지원·해시·미확인 경계](../specs/correction-evidence.md#viewer-observation). src/dartness/corrections/observation.py, src/dartness/corrections/html.py, src/dartness/disclosures/viewer.py, tests/corrections/test_correction_observation.py. 양쪽 본문 목록과 정정표를 읽으며 전체 원문 바인딩·금액 영향·최신 유효성은 확정하지 않음 |
| 원본·정정 연결 근거 입력 | [수집 후보·전체 원문/뷰어 해시·마감 대조](../specs/correction-evidence.md). src/dartness/corrections/evidence.py, tests/corrections/test_correction_evidence.py. 준비된 메타데이터 검사이며 의미 검증·자동 최신본 선택은 아님 |
| 상장법인 실제 연결 검증 | [실행 한도·결과·미확인 범위](../guides/listed-live-check.md). src/dartness/listed_live_check.py, tests/companies/test_listed_live_check.py. 실제 4,029회 호출·상장법인 2,770개·공시 365건 연결 및 결과 파일 대조 완료 |
| 실행일 상장법인·공시 연결 | [공식 원천·통합·예산·관측 한계](../specs/listed-universe.md). src/dartness/companies/universe.py, tests/companies/test_listed_universe.py. 전날 하루 실제 연결은 위 검증 기록 참조. 거래소 대조·정정/금액 판정은 미검증 |
| 여러 업무에서 같은 원문 검색 | [도구 선택과 예시](../guides/filing-tools.md#search), [지원 범위와 API](../specs/filing-tools.md#search), [TRY 사례](../evaluations/filing-search-try.md), [독립 대조 절차](../guides/filing-tools.md#independent-review), [주식보상 누락 사례](../evaluations/filing-search-compensation.md). src/dartness/disclosures/filing_search.py와 tests/disclosures/test_filing_search.py |
| 에이전트가 공시를 선택해 원문과 현금 검증으로 전달 | [도구 목록과 사용 예](../guides/filing-tools.md), [수집 계약](../specs/filing-tools.md). src/dartness/filing_tools.py와 src/dartness/disclosures/selected_filing.py. 테스트는 tests/cash/workflows/test_selected_filing_handoff.py |
| 전체 등록법인에서 정기보고서 후보 탐색 | [명령과 원문 연결 예시](../guides/filing-tools.md#discover), [등록·목록 대조와 월별 저장 계약](../specs/filing-tools.md#discover). 후보의 `list_manifest`를 기존 원문 도구에 전달 |
| 공통 공시 목록 수집 | [공통 도구와 평가용 수집의 경계](../consistency.md#arch-002), [공식 제한·입출력·실패 기준](../specs/disclosure-list.md). src/dartness/disclosures/listing.py, tests/disclosures/test_disclosure_list.py. 모집단 연결은 상장법인 계약 참조. 정정/금액 선택은 미구현 |
| 지정 법인 전체 유형 공시 이력 | [입력·상한·응답 보존](../guides/dart-live-check.md#filing-history). src/dartness/disclosures/collection.py, tests/disclosures/test_dart_history.py, tests/disclosures/test_history_request_budget.py. 현금 실행은 [목록 계약](../specs/disclosure-list.md)의 잔여 예산을 저장/재생/재개에 보존. 기존 목록 완전성을 재사용하며 관계/유효성/금액은 확정하지 않음 |
| 지정 접수번호 전체 원문 수집 | [명시적 모드·최대 2회·원문/키 보호](../guides/dart-live-check.md#exact-receipts). src/dartness/disclosures/receipts.py, src/dartness/dart_collect.py, tests/disclosures/test_dart_receipts.py. 원본/정정 선택 없이 지정 제출서류만 수집하며 관계·금액·전체 이력의 완전성은 판정하지 않음 |
| DART 실제 수집 | [수동 검사와 범위](../guides/dart-live-check.md), [평가용 여러 법인 수집](../guides/dart-live-check.md#evaluation-collection). 코드는 src/dartness/dart_collect.py, 워크플로는 .github/workflows/collect-filings.yml |
| Python 함수 복잡도 증가 | [함수별 기준과 해결 방법](../guides/quality-guards.md#complexity), scripts/check_complexity.py, tests/tooling/test_complexity_changes.py |
| 예외 처리·검사 우회 변경 | [적용 규칙·PR 비교·보고와 한계](../guides/quality-guards.md). scripts/check_quality_changes.py, dashboard/scripts/quality-markers.mjs |
| CI·브랜치 설정 | [검사와 설정 방법](../guides/ci.md) |
| 다른 법인 평가 결과 | [현금 표 추출 첫 평가와 수정 결과](../evaluations/cash-table-dart-2025.md). 자료는 tests/fixtures/cash/dart-2025-eval(현재 개발용), 테스트는 tests/evaluation/test_cash_eval_2025.py. [두 번째 평가(검증용 5개 법인)](../evaluations/cash-table-dart-2025-second.md)의 자료는 tests/fixtures/cash/dart-2025-eval-2, 테스트는 tests/evaluation/test_cash_eval_2025_second.py. [세 번째 평가(12월이 아닌 결산)](../evaluations/cash-table-dart-2025-third.md)는 tests/fixtures/cash/dart-2025-eval-3, tests/evaluation/test_cash_eval_2025_third.py |
| 테스트·정답 사례 준비 | [테스트 절차](../guides/testing.md), [실제 공시 초안](../cases/helixmith-cash.md) |
| 테스트가 실행하지 않은 코드 확인 | [Python 분기 커버리지](../guides/testing.md#coverage). pyproject.toml의 tool.coverage, .github/workflows/code.yml의 python-coverage 아티팩트 |
| 테스트가 버그를 잡는지 확인 | [변이 테스트](../guides/testing.md#mutation). 설정은 pyproject.toml의 [tool.mutmut], 대상은 src/dartness/cash/extraction/table.py |
| 문서 예시 테스트 작성 | [작성 규칙](../guides/testing.md#doc-examples). 로더는 tests/tooling/doc_examples.py, 연결 검사는 tests/tooling/test_docs_consistency.py |
| 위임·병합 판단 | [합의한 위임 정책](../guides/delegation.md) |
| docs→화면 생성·검사 | [동기화 범위](../design/management-screen.md). dashboard/scripts/system-status.mjs, dashboard/src/features/project-status/ProjectStatus.tsx, dashboard/scripts/system-status.test.mjs |
| 대시보드 코드 배치·참조 방향 | [기능별 폴더와 검사 범위](../design/dashboard-structure.md). dashboard/scripts/architecture.mjs, dashboard/scripts/architecture.test.mjs |
| 대시보드 구현·갱신 | [실행·데이터 원본·검사](../design/management-screen.md). dashboard/src/app/App.tsx와 dashboard/src/app/App.test.tsx. 개발 현황은 GitHub에서 확인하며 상태 스냅샷의 수동 실행은 dashboard/scripts/snapshot.mjs |
| 여러 에이전트로 동시 작업 | [작업 흐름의 공동 작업 규칙](../guides/development-workflow.md). 최신화·생성 파일·의미 충돌을 무엇이 강제하는지 표로 정리 |
| 에이전트 지침 변경·경로 검토 | [지침 보존 대조와 대표 작업](../design/agent-entrypoint.md). AGENTS.md는 진입점이며 정책 원본은 연결한 docs |
| 개발 작업 진행 | [작업 흐름](../guides/development-workflow.md), [정합성 검토](../consistency.md) |
| 세션 이어가기 | [다음 작업](../work-state.md) |
| 작업 완료 근거·개입·문제 확인 | [기록 기준과 실행 표](../work-results.md) 및 연결한 GitHub 이슈·PR. dashboard/scripts/work-results.mjs와 dashboard/scripts/work-results.test.mjs에서 문서 형식과 연결을 검사 |
| 작업 하나를 따라가기 | [작업 브리핑 양식과 목록](../briefings/index.md), [기존 합의와의 내용 검토](../consistency.md). 형식 검사는 tests/tooling/test_docs_consistency.py |
| 전체 진행 상황·방향 | [시스템 상태](../system-status.md). 단계별 상태를 바꾸면 지도와 표를 함께 고칩니다 |
| 개발 원칙·실행 평가 | [다섯 개발 원칙](../design/engineering-principles.md), [평가 기록](../record-forms/evaluation.md) |
| 정정 전체 자료·고정 정답 | [HD건설기계 개발용 사례](../cases/hd-construction-correction.md). tests/fixtures/corrections/hd-construction-2025, tests/disclosures/test_correction_case.py. 전체 원문은 별도 데이터 커밋에 보존하며 기본 후보 v1은 두 후보를 보류하며 검증된 상위 최신 실행은 위 계약 참조 |
| 원본·정정공시 연결 조사 | [공식 근거·실제 원본/정정 한 쌍·검증 계획](../design/correction-linking.md). 초기 조사 기록이며 후속 원문 연결/지원 범위의 선택 구현은 위 최신 선택 계약 참조 |
| 공시 후보 범위·근거 보존 | [공시 후보 계약](../specs/common-query-contract.md). src/dartness/disclosures/candidate.py, tests/disclosures/test_disclosure_candidate.py. 같은 날짜의 여러 후보는 보류하고 수집·현금 추출 파일과 분리합니다 |
| 공통 날짜 입력·선택 코드 | [Python 계약 v1](../specs/common-query-contract.md). src/dartness/query/contract.py, tests/query/test_query_contract.py. 날짜 선택은 원문 선정·조건 판정이 아닙니다 |
| 공통 조회·시점·출력 합의 | [계약 초안](../specs/common-query-contract.md). 전수 범위·최신/지정일·개월 선택지·달력 계산·분할 조회 요구·정정·엑셀 옵션과 미구현 경계를 확인합니다 |
| 올인원 조회 유형·분기 설계 | [유형별 입력·결과·근거·미결](../specs/query-types.md), [공통/개별 책임](../design/architecture.md). 현금 외 모듈·라우터는 미구현 |
| 현금 표 추출 | [선정 구간의 지원 범위](../specs/cash-table-extraction.md). src/dartness/cash/extraction/table.py, tests/cash/extraction/test_cash_table.py. 계정명 정리는 src/dartness/finance/account_label.py, tests/finance/test_account_label.py |
| 현금 조회 범위·계약 | [확정한 범위와 CASH-001~003](../specs/requirements.md#cash-scope), [규칙별 예시](../specs/cash-query-contract.md#examples), [Python 계약 v1과 한계](../specs/cash-query-contract.md). src/dartness/cash/contract.py, tests/cash/test_cash_contract.py |
| 조회 중 부모와 검토 세션 연결 | [역할별 요청](../specs/cash-cell-review.md#native-parent), [저장 자료 대조](../evaluations/cash-cell-review-2026.md#native-parent). `src/dartness/review/native_cash_review.py`, `universe_cash_runner.py`, `tests/review/test_cash_review_command.py` |
| 보류한 공시 더 조사하기 | [선택 순서](../specs/latest-cash-source.md#filing-selection), [XBRL 조회](../guides/filing-tools.md#xbrl), [검토 연결](../specs/cash-cell-review.md#held-investigation), [네 회사 대조](../evaluations/cash-xbrl-2026.md) |
| 두 표의 잔액 차이 | [보류 기준](../specs/cash-query-contract.md#statement-comparison), [한 번 더 읽기](../specs/cash-cell-review.md#statement-review), [실제 원문 대조](../evaluations/cash-cell-review-2026.md#statement-comparison). `cash/verification/statements.py`, `cash/verification/statement_review.py`, `tests/cash/workflows/test_statement_conflict_routes.py` |
| 현금흐름표 기말 현금 | [근거 조건과 원문 사례](../specs/cash-table-extraction.md#closing-cash-flow). `cash/extraction/document_cash.py`, `cash/extraction/cash_flow.py`, `tests/cash/extraction/test_cash_flow_evidence.py`. 재무상태표의 계정 부재를 확인한 같은 공시의 당기말만 검증. [표준 계정 대조](../briefings/0280-cash-flow-xbrl.md)와 `tests/cash/workflows/test_closing_cell_xbrl.py` |
| 공시에 공개한 원화 참고표 | [기말환율·원화 표시액 검증](../specs/cash-query-contract.md#issuer-krw-reference). src/dartness/cash/extraction/document_cash.py·issuer_fx.py, tests/cash/extraction/test_issuer_krw_cash.py |
| 기능·데이터 계약 설계 | [요구사항](../specs/requirements.md), [판단 경계](../design/architecture.md) |
| 엑셀 양식·근거 금액 바로가기 | [출력 예시](../specs/output-example.md), [금액 위치 검증](../specs/cash-report-slice.md#table-link). src/dartness/cash/verification/viewer.py에서 공식 표를 대조하고 src/dartness/cash/workbook.py에서 기록된 강조 주소를 사용합니다. tests/cash/verification/test_cash_viewer.py, tests/cash/test_cash_workbook.py |
| 문서·메모리 운영 | [운영 기준](../design/documentation.md). 문서 경로·규칙 ID·작업 상태 형식 검사는 tests/tooling/test_docs_consistency.py |

갱신 기준: 이 설정에서 생성한 docs 문서. 참조 문서가 바뀌면 관련 안내를 재검토합니다. 실제 구현이 추가되면 검증한 코드·테스트 위치를 연결합니다. 없는 파일을 예상 경로로 연결하지 않습니다.

<a id="amount"></a>
## 자연어 요청의 조건 확인

[입력 계약](../specs/query-intake.md), [런타임 사용 안내](../guides/query-intake.md)를 봅니다. src/dartness/query/intake.py·query_intake_cli.py와 tests/query/test_query_intake.py·test_query_intake_cli.py가 누락 질문·기본값·응답·날짜 계약을 검사합니다. 자연어 의미 해석·실제 버튼 클릭·자동 수집 실행을 증명하는 검사는 아닙니다.

## 금액 처리 안내

AMOUNT-001의 기준은 [요구사항의 정확성과 근거](../specs/requirements.md#accuracy)입니다. 단위를 확인할 수 없는 금액은 추정하지 않고 확인 필요로 처리합니다. [현재 검토 상태](../consistency.md#amount-001)에서 구현 여부를 확인합니다. [금액 단위 처리](../specs/amounts.md)에 입력·출력과 지원 범위를 정의했습니다. 구현은 src/dartness/finance/amounts.py, 검증은 tests/finance/test_amounts.py입니다. 정상 변환은 공시 사실의 검증 완료를 뜻하지 않습니다.

## 실제 DART 수집 결과

[수동 검사 기록](../guides/dart-live-check.md)에서 헬릭스미스의 실제 접수번호 20260320001142와 ZIP·XML 해시를 확인할 수 있습니다. 원문 수집 성공이며 재무정보 추출 정답 검증은 아닙니다.

`compare`는 전체 공시 목록에서 고른 법인별 결과와 개별 조회를 대조하는 수동 표본 검증입니다. [실행 방법](../guides/listed-live-check.md#market-listing-comparison)

최신 현금 조회의 `shared_listing` 시범 경로는 전체 목록의 원시 페이지를 검증해 법인코드별로 나눕니다. `disclosures/market_history.py`의 공유 원천과 `cash/workflows/universe.py`의 현금 연결을 봅니다. [공유 목록 계약](../specs/universe-cash-run.md#shared-market-listing)

## DART 연동 방식

[외부 도구 사용 결정](../guides/dart-live-check.md)을 따릅니다. 외부 DART MCP·스킬·전용 래퍼는 도입하지 않고 공식 API를 직접 호출합니다. 범용 개발 도구는 계속 사용합니다.
## 실제 공시 자료

헬릭스미스 2025년 말 연결 자료를 [개발용 초안](../cases/helixmith-cash.md)으로 확인했습니다. 재무상태표는 원, 주석은 천원이며 두 값은 53원 차이가 있습니다. 사용자와 이번 53원 차이는 기본 표에서 경고하지 않고 내부 기록에 보존하기로 합의했습니다. 보편적인 자동 오차 판정은 아직 구현하지 않았습니다. 추출기가 이 자료를 통과했다고 해석하지 않습니다.

- 명부 수집 속도 조사: [공식 제약과 소수 비교](../design/universe-speed-options.md). PR #123은 공개 20개 법인·80회 확대 비교입니다. 운영 수집 기준 변경과 구분합니다.

최신·일괄 조회의 공시 선택과 검토 연결은 `.agents/skills/dartness-cash/SKILL.md`와 [실행 설정](../specs/intake-cash-execution.md)에서 찾습니다. 기존 단일 연도 지정과 공시별 선택을 구분합니다.

소수 공개 법인의 실제 API 연결 범위·사전 대조값·호출 한도는 [표본 API 평가](../evaluations/sample-financial-api-2026.md)를 봅니다. 전체 명부 수집 없이 기존 small_cash_e2e 경로를 재사용합니다.

실행 경로·저장 기록 어댑터·엑셀 대조는 [조사 실행 관측](../design/execution-observation.md)을 봅니다. dashboard/src/features/execution-trace와 src/dartness/small_cash_e2e.py에 있습니다. 시스템 지도는 [시스템 상태](../system-status.md#system-map)에서 생성합니다.

보류 회사의 금액 위치를 에이전트가 찾은 뒤 확정하는 조건은 [보류 해제](../specs/cash-cell-review.md#hold-release), [실행 방법](../guides/cash-checkpoint.md#agent-reviews), [두 회사의 실제 세션 검증](../evaluations/cash-cell-review-2026.md#real-cells-277)을 봅니다. 원문 셀/기간/단위 선택·반례·네이티브/저장 재생은 [셀 검수 계약](../specs/cash-cell-review.md), [실행 평가](../evaluations/cash-cell-review-2026.md)를 봅니다. cash/extraction/source_cells.py·cash/verification/cell_review.py·cash_cell_handoff.py와 cash_report 선택 옵션을 확인합니다. 저장 자료의 검토 대상 선별은 cash/workflows/survey.py의 `survey_cell_tasks`와 tests/cash/workflows/test_latest_cash_cell_review.py에서 봅니다. [검토 연결](../specs/cash-cell-review.md#batch-review)은 review_survey_cells, batch_cell_reader와 run_cash_slice에서 확인합니다. tests/review/test_cash_batch_review.py와 tests/cash/extraction/test_cash_competing_headers.py가 실패 사례를 다룹니다. 기본 실행은 세션을 호출하지 않습니다. [실제 표 구조 평가](../evaluations/cash-cell-review-2026.md#public-table-structure)에는 병합 머리글의 위치 보존과 중첩·병합 길이 한도 사례가 있습니다.
