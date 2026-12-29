# Python 코드와 테스트 찾기

작업별 시작점과 기준 문서는 [Python 코드 구조](python-layout.md)에서 확인하세요.
업무별로 구현과 테스트를 모았습니다. 파일을 누르면 GitHub에서 열립니다.

커밋할 파일을 기준으로 만듭니다. [갱신 방법](python-layout.md#refresh-map) 참조.

## 실행 명령과 패키지 설정

**구현** · `src/dartness/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/__init__.py) ·
[`cash_bundle_runner.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash_bundle_runner.py) ·
[`cash_report.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash_report.py) ·
[`company_listing_comparison.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/company_listing_comparison.py) ·
[`dart_collect.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/dart_collect.py) ·
[`dart_smoke.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/dart_smoke.py) ·
[`filing_tools.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/filing_tools.py) ·
[`listed_live_check.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/listed_live_check.py) ·
[`profile_speed_probe.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/profile_speed_probe.py) ·
[`query_intake_cli.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/query_intake_cli.py) ·
[`small_cash_e2e.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/small_cash_e2e.py) ·
[`subagent_handoff.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/subagent_handoff.py) ·
[`universe_cash_runner.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/universe_cash_runner.py)

**테스트** · `tests/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/__init__.py)

## 조회 조건과 추가 질문

**구현** · `src/dartness/query/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/query/__init__.py) ·
[`contract.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/query/contract.py) ·
[`intake.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/query/intake.py)

**테스트** · `tests/query/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/query/__init__.py) ·
[`test_confirmed_cash_search.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/query/test_confirmed_cash_search.py) ·
[`test_query_contract.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/query/test_query_contract.py) ·
[`test_query_intake.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/query/test_query_intake.py) ·
[`test_query_intake_cli.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/query/test_query_intake_cli.py)

## 법인 명부와 기업 정보

**구현** · `src/dartness/companies/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/companies/__init__.py) ·
[`exclusions.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/companies/exclusions.py) ·
[`profile_pool.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/companies/profile_pool.py) ·
[`universe.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/companies/universe.py)

**테스트** · `tests/companies/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/__init__.py) ·
[`test_exclusions.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/test_exclusions.py) ·
[`test_listed_live_check.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/test_listed_live_check.py) ·
[`test_listed_universe.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/test_listed_universe.py) ·
[`test_profile_pool.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/test_profile_pool.py) ·
[`test_profile_speed_probe.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/test_profile_speed_probe.py) ·
[`test_registry_fields.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/companies/test_registry_fields.py)

## 공시 수집과 원문 검색

**구현** · `src/dartness/disclosures/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/__init__.py) ·
[`bundle.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/bundle.py) ·
[`candidate.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/candidate.py) ·
[`changes.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/changes.py) ·
[`client.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/client.py) ·
[`collection.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/collection.py) ·
[`coverage.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/coverage.py) ·
[`document.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/document.py) ·
[`filing_search.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/filing_search.py) ·
[`history.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/history.py) ·
[`key_failover.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/key_failover.py) ·
[`listing.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/listing.py) ·
[`listing_comparison.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/listing_comparison.py) ·
[`local_tools.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/local_tools.py) ·
[`market_discovery.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/market_discovery.py) ·
[`market_history.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/market_history.py) ·
[`own_balance.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/own_balance.py) ·
[`receipts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/receipts.py) ·
[`responses.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/responses.py) ·
[`section.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/section.py) ·
[`selected_filing.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/selected_filing.py) ·
[`types.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/types.py) ·
[`viewer.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/viewer.py) ·
[`viewer_client.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/viewer_client.py) ·
[`xbrl.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/disclosures/xbrl.py)

**테스트** · `tests/disclosures/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/__init__.py) ·
[`test_correction_case.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_correction_case.py) ·
[`test_coverage.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_coverage.py) ·
[`test_dart_collect.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_dart_collect.py) ·
[`test_dart_history.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_dart_history.py) ·
[`test_dart_key_failover.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_dart_key_failover.py) ·
[`test_dart_receipts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_dart_receipts.py) ·
[`test_dart_smoke.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_dart_smoke.py) ·
[`test_disclosure_candidate.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_disclosure_candidate.py) ·
[`test_disclosure_list.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_disclosure_list.py) ·
[`test_filing_changes.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_filing_changes.py) ·
[`test_filing_search.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_filing_search.py) ·
[`test_filing_tools.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_filing_tools.py) ·
[`test_filing_xbrl.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_filing_xbrl.py) ·
[`test_full_period_company_listing.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_full_period_company_listing.py) ·
[`test_history_request_budget.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_history_request_budget.py) ·
[`test_listing_comparison.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_listing_comparison.py) ·
[`test_market_discovery.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_market_discovery.py) ·
[`test_market_history.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_market_history.py) ·
[`test_public_table_structure.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_public_table_structure.py) ·
[`test_xbrl_facts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/disclosures/test_xbrl_facts.py)

## 정정공시와 원본 연결

**구현** · `src/dartness/corrections/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/corrections/__init__.py) ·
[`details.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/corrections/details.py) ·
[`evidence.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/corrections/evidence.py) ·
[`html.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/corrections/html.py) ·
[`observation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/corrections/observation.py) ·
[`titles.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/corrections/titles.py)

**테스트** · `tests/corrections/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/__init__.py) ·
[`test_correction_evidence.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_correction_evidence.py) ·
[`test_correction_observation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_correction_observation.py) ·
[`test_errata_appendix.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_errata_appendix.py) ·
[`test_errata_boundaries.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_errata_boundaries.py) ·
[`test_errata_details.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_errata_details.py) ·
[`test_errata_paragraphs.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_errata_paragraphs.py) ·
[`test_errata_row_groups.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/corrections/test_errata_row_groups.py)

## 계정 이름과 금액 단위

**구현** · `src/dartness/finance/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/finance/__init__.py) ·
[`account_label.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/finance/account_label.py) ·
[`amounts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/finance/amounts.py)

**테스트** · `tests/finance/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/finance/__init__.py) ·
[`test_account_label.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/finance/test_account_label.py) ·
[`test_amounts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/finance/test_amounts.py)

## 현금 조회 기준과 결과

**구현** · `src/dartness/cash/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/__init__.py) ·
[`checkpoint.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/checkpoint.py) ·
[`contract.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/contract.py) ·
[`evidence.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/evidence.py) ·
[`result.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/result.py) ·
[`stored_json.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/stored_json.py) ·
[`workbook.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workbook.py)

**테스트** · `tests/cash/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/__init__.py) ·
[`test_api_workbook_source_units.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_api_workbook_source_units.py) ·
[`test_cash_checkpoint.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_cash_checkpoint.py) ·
[`test_cash_contract.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_cash_contract.py) ·
[`test_cash_result_integrity.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_cash_result_integrity.py) ·
[`test_cash_review_reasons.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_cash_review_reasons.py) ·
[`test_cash_workbook.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_cash_workbook.py) ·
[`test_xbrl_checkpoint.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/test_xbrl_checkpoint.py)

## 현금 금액과 기간 읽기

**구현** · `src/dartness/cash/extraction/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/__init__.py) ·
[`candidates.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/candidates.py) ·
[`cash_flow.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/cash_flow.py) ·
[`document_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/document_cash.py) ·
[`financial_payload.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/financial_payload.py) ·
[`issuer_fx.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/issuer_fx.py) ·
[`own_flow.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/own_flow.py) ·
[`own_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/own_review.py) ·
[`own_statement.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/own_statement.py) ·
[`source_cells.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/source_cells.py) ·
[`table.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/table.py) ·
[`xbrl.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/extraction/xbrl.py)

**테스트** · `tests/cash/extraction/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/__init__.py) ·
[`test_cash_competing_headers.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_cash_competing_headers.py) ·
[`test_cash_filing_regressions.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_cash_filing_regressions.py) ·
[`test_cash_flow_evidence.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_cash_flow_evidence.py) ·
[`test_cash_table.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_cash_table.py) ·
[`test_corporate_own_basis.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_corporate_own_basis.py) ·
[`test_financial_context.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_financial_context.py) ·
[`test_financial_row_identity.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_financial_row_identity.py) ·
[`test_issuer_krw_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_issuer_krw_cash.py) ·
[`test_own_balance_boundaries.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_balance_boundaries.py) ·
[`test_own_balance_format.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_balance_format.py) ·
[`test_own_flow.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_flow.py) ·
[`test_own_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_review.py) ·
[`test_own_statement_conflicts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_statement_conflicts.py) ·
[`test_own_statement_layouts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_statement_layouts.py) ·
[`test_own_statement_presentation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_statement_presentation.py) ·
[`test_own_statement_typography.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/extraction/test_own_statement_typography.py)

## 현금 금액과 원문 대조

**구현** · `src/dartness/cash/verification/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/__init__.py) ·
[`cell_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/cell_review.py) ·
[`flow_history.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/flow_history.py) ·
[`interpretation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/interpretation.py) ·
[`statement_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/statement_review.py) ·
[`statements.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/statements.py) ·
[`viewer.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/viewer.py) ·
[`viewer_result.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/verification/viewer_result.py)

**테스트** · `tests/cash/verification/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/__init__.py) ·
[`test_cash_cell_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_cell_review.py) ·
[`test_cash_flow_history.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_flow_history.py) ·
[`test_cash_flow_source_priority.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_flow_source_priority.py) ·
[`test_cash_flow_viewer.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_flow_viewer.py) ·
[`test_cash_interpretation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_interpretation.py) ·
[`test_cash_statement_comparison.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_statement_comparison.py) ·
[`test_cash_statement_consistency.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_statement_consistency.py) ·
[`test_cash_viewer.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_cash_viewer.py) ·
[`test_own_statement_comparison.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_own_statement_comparison.py) ·
[`test_statement_comparability.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_statement_comparability.py) ·
[`test_statement_periods.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_statement_periods.py) ·
[`test_viewer_disagreement.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_viewer_disagreement.py) ·
[`test_viewer_path_regression.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_viewer_path_regression.py) ·
[`test_viewer_result.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/verification/test_viewer_result.py)

## 정정 전후 현금 금액 비교

**구현** · `src/dartness/cash/corrections/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/corrections/__init__.py) ·
[`binding.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/corrections/binding.py) ·
[`comparison.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/corrections/comparison.py)

**테스트** · `tests/cash/corrections/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/__init__.py) ·
[`test_correction_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_correction_cash.py) ·
[`test_errata_formats.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_errata_formats.py) ·
[`test_errata_integrity.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_errata_integrity.py) ·
[`test_errata_presentation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_errata_presentation.py) ·
[`test_later_quarter.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_later_quarter.py) ·
[`test_native_correction.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_native_correction.py) ·
[`test_quarter_titles.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_quarter_titles.py) ·
[`test_same_day_cash_correction.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_same_day_cash_correction.py) ·
[`test_same_day_cash_correction_observation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_same_day_cash_correction_observation.py) ·
[`test_sls_cash_correction.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_sls_cash_correction.py) ·
[`test_statement_correction.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_statement_correction.py) ·
[`test_universe_cash_correction.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/corrections/test_universe_cash_correction.py)

## 현금 조회 순서와 재개

**구현** · `src/dartness/cash/workflows/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/__init__.py) ·
[`bundle.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/bundle.py) ·
[`crosscheck.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/crosscheck.py) ·
[`filing_attachments.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/filing_attachments.py) ·
[`filing_notices.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/filing_notices.py) ·
[`filing_selection.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/filing_selection.py) ·
[`financial_api.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/financial_api.py) ·
[`financial_routing.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/financial_routing.py) ·
[`full_evaluation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/full_evaluation.py) ·
[`intake.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/intake.py) ·
[`investigation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/investigation.py) ·
[`latest.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/latest.py) ·
[`report.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/report.py) ·
[`snapshot.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/snapshot.py) ·
[`survey.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/survey.py) ·
[`universe.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/cash/workflows/universe.py)

**테스트** · `tests/cash/workflows/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/__init__.py) ·
[`test_cash_execution_contract.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_execution_contract.py) ·
[`test_cash_filing_notices.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_filing_notices.py) ·
[`test_cash_filing_selection.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_filing_selection.py) ·
[`test_cash_financial_api.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_financial_api.py) ·
[`test_cash_financial_api_conflicts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_financial_api_conflicts.py) ·
[`test_cash_investigation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_investigation.py) ·
[`test_cash_investigation_guards.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_investigation_guards.py) ·
[`test_cash_notice_collection.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_notice_collection.py) ·
[`test_cash_report.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_report.py) ·
[`test_cash_snapshot.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_snapshot.py) ·
[`test_cash_survey.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_survey.py) ·
[`test_cash_workflow_contract.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_cash_workflow_contract.py) ·
[`test_checkpoint_runner.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_checkpoint_runner.py) ·
[`test_closing_cell_xbrl.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_closing_cell_xbrl.py) ·
[`test_collection_bundle.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_collection_bundle.py) ·
[`test_intake_cash_execution.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_intake_cash_execution.py) ·
[`test_latest_annual_attachments.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_annual_attachments.py) ·
[`test_latest_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_cash.py) ·
[`test_latest_cash_attachments.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_cash_attachments.py) ·
[`test_latest_cash_cell_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_cash_cell_review.py) ·
[`test_latest_cash_conflicts.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_cash_conflicts.py) ·
[`test_latest_cash_guards.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_cash_guards.py) ·
[`test_latest_period_scope.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_latest_period_scope.py) ·
[`test_own_balance_crosscheck.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_own_balance_crosscheck.py) ·
[`test_periodic_notice_scope.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_periodic_notice_scope.py) ·
[`test_pinned_cash_roster.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_pinned_cash_roster.py) ·
[`test_provider_stop.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_provider_stop.py) ·
[`test_selected_filing_handoff.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_selected_filing_handoff.py) ·
[`test_small_cash_e2e.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_small_cash_e2e.py) ·
[`test_statement_conflict_routes.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_statement_conflict_routes.py) ·
[`test_survey_financial_api.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_survey_financial_api.py) ·
[`test_universe_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_universe_cash.py) ·
[`test_universe_cash_runner.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_universe_cash_runner.py) ·
[`test_universe_parallel_runner.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_universe_parallel_runner.py) ·
[`test_universe_shared_listing.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_universe_shared_listing.py) ·
[`test_universe_xbrl.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_universe_xbrl.py) ·
[`test_withdrawal_scope.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/cash/workflows/test_withdrawal_scope.py)

## 채무증권 발행과 주관 이력

**구현** · `src/dartness/debt/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/debt/__init__.py) ·
[`model.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/debt/model.py) ·
[`schema.sql`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/debt/schema.sql) ·
[`store.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/debt/store.py)

**테스트** · `tests/debt/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/debt/__init__.py) ·
[`test_issue_store.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/debt/test_issue_store.py)

## 에이전트 검토와 실행 권한

**구현** · `src/dartness/review/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/review/__init__.py) ·
[`cash_cell_handoff.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/review/cash_cell_handoff.py) ·
[`interpretation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/review/interpretation.py) ·
[`interpretation_records.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/review/interpretation_records.py) ·
[`native_cash_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/review/native_cash_review.py) ·
[`reader_sandbox.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/review/reader_sandbox.py)

**테스트** · `tests/review/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/__init__.py) ·
[`test_cash_automatic_routing.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_cash_automatic_routing.py) ·
[`test_cash_batch_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_cash_batch_review.py) ·
[`test_cash_cell_handoff.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_cash_cell_handoff.py) ·
[`test_cash_review_command.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_cash_review_command.py) ·
[`test_interpretation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_interpretation.py) ·
[`test_native_cash_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_native_cash_review.py) ·
[`test_native_cash_runner.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_native_cash_runner.py) ·
[`test_native_role_scope.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_native_role_scope.py) ·
[`test_reader_sandbox.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_reader_sandbox.py) ·
[`test_statement_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_statement_review.py) ·
[`test_statement_review_batch.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_statement_review_batch.py) ·
[`test_subagent_handoff.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/review/test_subagent_handoff.py)

## 조회 결과 평가

**구현** · `src/dartness/evaluation/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/evaluation/__init__.py) ·
[`sample_reuse.py`](https://github.com/YUJAEYUN/Dartness/blob/main/src/dartness/evaluation/sample_reuse.py)

**테스트** · `tests/evaluation/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/__init__.py) ·
[`test_agent_review_assembly.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_agent_review_assembly.py) ·
[`test_assemble_cash_evaluation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assemble_cash_evaluation.py) ·
[`test_assembly_financial_api.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assembly_financial_api.py) ·
[`test_assembly_prior_balance_conflict.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assembly_prior_balance_conflict.py) ·
[`test_assembly_statement_conflict.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assembly_statement_conflict.py) ·
[`test_assembly_viewer_conflict.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assembly_viewer_conflict.py) ·
[`test_assembly_xbrl.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assembly_xbrl.py) ·
[`test_assembly_xbrl_correction.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_assembly_xbrl_correction.py) ·
[`test_cash_assembly_conditions.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_assembly_conditions.py) ·
[`test_cash_eval_2025.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_eval_2025.py) ·
[`test_cash_eval_2025_second.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_eval_2025_second.py) ·
[`test_cash_eval_2025_third.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_eval_2025_third.py) ·
[`test_cash_fiscal_periods.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_fiscal_periods.py) ·
[`test_cash_market_release.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_market_release.py) ·
[`test_cash_review_queue.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_cash_review_queue.py) ·
[`test_closing_cash_evidence.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_closing_cash_evidence.py) ·
[`test_full_cash_evaluation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_full_cash_evaluation.py) ·
[`test_m1_strict_assembly.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_m1_strict_assembly.py) ·
[`test_native_source_evaluation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_native_source_evaluation.py) ·
[`test_recheck_market_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_recheck_market_cash.py) ·
[`test_recorded_cash_replay.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_recorded_cash_replay.py) ·
[`test_release_exclusions.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_release_exclusions.py) ·
[`test_sample_reuse.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_sample_reuse.py) ·
[`test_saved_cash_consistency.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_saved_cash_consistency.py) ·
[`test_sk_reits_close.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_sk_reits_close.py) ·
[`test_unverified_closing_amount.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/evaluation/test_unverified_closing_amount.py)

## 코드 의존성 검사

**테스트** · `tests/architecture/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/architecture/__init__.py) ·
[`import_graph.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/architecture/import_graph.py) ·
[`test_cash_architecture.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/architecture/test_cash_architecture.py) ·
[`test_cash_without_excel.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/architecture/test_cash_without_excel.py) ·
[`test_interpretation_architecture.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/architecture/test_interpretation_architecture.py) ·
[`test_package_boundaries.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/architecture/test_package_boundaries.py)

## 개발과 검증 도구

**개발 도구** · `scripts/`

[`assemble_cash_evaluation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/assemble_cash_evaluation.py) ·
[`cash_agent_reviews.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/cash_agent_reviews.py) ·
[`cash_review_output.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/cash_review_output.py) ·
[`cash_review_queue.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/cash_review_queue.py) ·
[`cash_saved_result.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/cash_saved_result.py) ·
[`cash_workbook_verification.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/cash_workbook_verification.py) ·
[`check_briefing_required.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/check_briefing_required.py) ·
[`check_complexity.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/check_complexity.py) ·
[`check_issue_claim.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/check_issue_claim.py) ·
[`check_pr_policy.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/check_pr_policy.py) ·
[`check_quality_changes.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/check_quality_changes.py) ·
[`check_reader_isolation.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/check_reader_isolation.py) ·
[`export_cash_run_review.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/export_cash_run_review.py) ·
[`prepare_cash_filings.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/prepare_cash_filings.py) ·
[`prepare_cash_reviews.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/prepare_cash_reviews.py) ·
[`python_map.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/python_map.py) ·
[`recheck_market_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/recheck_market_cash.py) ·
[`release_market_cash.py`](https://github.com/YUJAEYUN/Dartness/blob/main/scripts/release_market_cash.py)

**테스트** · `tests/tooling/`

[`__init__.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/__init__.py) ·
[`doc_examples.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/doc_examples.py) ·
[`test_briefing_required.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_briefing_required.py) ·
[`test_complexity_changes.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_complexity_changes.py) ·
[`test_docs_consistency.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_docs_consistency.py) ·
[`test_exception_lint.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_exception_lint.py) ·
[`test_issue_claim.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_issue_claim.py) ·
[`test_pr_policy.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_pr_policy.py) ·
[`test_python_map.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_python_map.py) ·
[`test_quality_changes.py`](https://github.com/YUJAEYUN/Dartness/blob/main/tests/tooling/test_quality_changes.py)
