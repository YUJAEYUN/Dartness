# 작업 브리핑

상태: 2026-11-23 사용자와 정한 양식입니다. 같은 날 기능·명세 PR에는 브리핑을 필수로 하기로 했습니다.

작업 하나를 사람이 몇 분 안에 따라갈 수 있도록 한 장으로 요약합니다. PR 본문은 리뷰와 기록을 위해 자세히 쓰고, 브리핑은 사람이 판단해야 할 것만 앞에 둡니다. 브리핑은 해당 PR 시점의 작업을 요약한 2차 자료입니다. 구현 사실은 해당 PR·코드·테스트와 대조하고, 현재 진행 상태는 시스템 상태와 이슈에서 확인합니다. 요구사항·판정 기준의 원본은 관련 docs이며 브리핑이 덮어쓰지 않습니다. 구현과 기준 문서가 다르면 불일치로 남기고 어느 쪽을 수정할지 검토합니다.

## 목록

| 브리핑 | 종류 |
|---|---|
| [#281 정정공시와 결산 기간이 다른 법인의 현금 대조](0281-cash-corrections.md) | 정정표 원문과 당기말 금액 확인 |
| [#280 현금흐름표 기말 잔액을 XBRL과 대조하는 방법](0280-cash-flow-xbrl.md) | 원문 기말 칸과 표준 계정 확인 |
| [#278 에이전트가 찾은 금액으로 보류를 해제하는 방법](0278-agent-located-cash.md) | 금액 위치 찾기와 원문 대조 |
| [#276 상장법인 전수 결과를 내보내기 전 확인할 것](0276-market-cash.md) | 명부와 공시 목록, 미달 근거 검증 |
| [#275 같은 공시에서 현금 금액 다시 확인하기](0275-cash-crosscheck.md) | 최신 원문과 XBRL 대조 |
| [#273 공시 제목과 정정 전후의 현금 확인](0273-cash-evidence.md) | 공시 선택과 재무제표 대조 |
| [#271 철회한 거래와 정기보고서 구분하기](0271-cash-withdrawals.md) | 공시 목록과 원문 검증 |
| [#268 공시 변경과 전수 확인 범위](0268-filing-changes.md) | 누락 검사와 재조사 |
| [#265 업무별 코드와 테스트 찾기](0265-python-layout.md) | 코드 탐색과 의존성 검사 |
| [#263 채무증권 발행 건과 주관 이력 구분하기](0263-debt-issuance.md) | 발행액 집계와 원문 대조 |
| [#261 정정표의 제출일과 보고 기간 구분하기](0261-errata-formats.md) | 같은 날 제출한 분기보고서 검증 |
| [#259 현금 잔액이 다르면 정정과 이전 분기까지 확인하기](0259-filing-evidence.md) | 보류한 공시 추가 조사 |
| [#257 공시별로 재무 API 대조와 원문 검토 나누기](0257-cash-routing.md) | 공시별 대조와 검토 |
| [#256 어려운 현금 표만 별도 세션에서 다시 읽기](0256-native-cash-review.md) | 현금 조회와 검토 연결 |
| [#255 같은 공시에서 두 표의 현금 잔액이 다를 때](0255-cash-statement-comparison.md) | 현금 대조와 독립 검토 |
| [#253 제출기한 연장과 임시주총 철회가 있어도 재무제표 찾기](0253-cash-filing-notices.md) | 공시 목록과 원문 검증 |
| [#251 읽기 어려운 현금 표를 다시 확인하고 최초 결과 보존하기](0251-cash-batch-review.md) | 독립 검토와 엑셀 검증 |
| [#250 공시 검색에서 놓친 근거 찾기](0250-filing-search-gaps.md) | 원문 검색과 독립 대조 |
| [#248 원문과 화면의 현금 금액이 다르면 보류하기](0248-viewer-amount-conflict.md) | 금액 대조와 결과 통합 |
| [#247 저장한 공시에서 여러 질문의 근거 찾기](0247-filing-search.md) | 공통 도구와 TRY 실험 |
| [#244 다시 읽을 수 있는 재무상태표만 검토에 넘기기](0244-cell-review-preparation.md) | 검토 대상 선별 |
| [#243 한 문장의 요청이 공시 근거와 엑셀이 되기까지](0243-runtime-manual.md) | 실행 매뉴얼과 전수 검증 |
| [#241 현금 조회에서 서로 다른 근거가 섞이지 않도록 검사하기](0241-cash-consistency.md) | 공시와 저장 결과 검증 |
| [#237 엑셀 저장 도구가 없어도 현금 조회하기](0237-cash-excel-boundary.md) | 조회와 엑셀 저장 |
| [#235 현금 조회가 멈춘 지점과 금액을 보류한 이유 찾기](0235-cash-execution.md) | 코드 구조와 검증 |
| [#231 현금 조회 코드를 단계별로 나누기](0231-cash-workflow.md) | 코드 구조와 검증 |
| [#229 현금 조회 결과와 원문을 끝까지 대조하기](0229-cash-integrity.md) | 원문 검증과 결과 보존 |
| [#227 현금 결과의 기간·재무 범위·원문 금액 확인](0227-cash-result-consistency.md) | 결과와 근거 |
| [#225 현금 공시 근거와 저장 결과 검증 구조 정리](0225-cash-evidence-flow.md) | 수집과 근거 검증 |
| [#224 가져온 현금 결과를 조회 조건과 다시 대조](0224-cash-import-validation.md) | 결과와 근거 |
| [#221 현금 조회가 어디까지 됐는지 화면에 표시](0221-cash-result-language.md) | 결과와 근거 |
| [#219 현금 조회 베타에서 조건 확인부터 엑셀까지 연결](0219-cash-beta-integration.md) | 베타 실행 검증 |
| [#215 확정한 현금 조건과 공시 검색 범위 확인](0215-confirmed-cash-search.md) | 입력·실행 연결 |
| [#218 전수 현금 조회에서 공식 정정표 자동 확인과 재개](0218-auto-cash-correction.md) | 공시 수집과 재개 |
| [#217 최신 공시의 보류 셀 재검사](0217-latest-cash-cell-recheck.md) | 원문 현금 검증 |
| [#216 현금 전수 결과와 같은 엑셀 확인](0216-cash-run-review.md) | 근거와 출력 |
| [#210 같은 공시의 현금흐름표 기말 현금 확인](0210-closing-cash-flow.md) | 원문 현금 검증 |
| [#209 같은 날 제출된 분기보고서의 정정본 확인](0209-same-day-quarterly-correction.md) | 최신 원문 선택 |
| [#208 법인 자체 재무상태표의 다른 서식에서 현금 확인](0208-own-balance-format.md) | 원문 현금 검증 |
| [#207 현금 근거를 원문 금액 위치로 연결](0207-cash-evidence-highlight.md) | 근거와 출력 |
| [#205 별개 거래계획 철회와 최신 현금 조회](0205-cash-withdrawal.md) | 최신 원문 선택 |
| [#204 DART 호출 한도 초과 시 예비 키로 이어서 조회](0204-dart-key-failover.md) | 공시 수집 |
| [#202 전체 공시 목록에서 먼저 정기보고서 후보 찾기](0202-market-discovery.md) | 공시 후보 탐색 |
| [#199 실행일 명부에서 현금 전수 검증 이어가기](0199-full-cash-evaluation.md) | 전수 실행 |
| [#197 공시에 공개한 원화 참고표로 현금 판정](0197-issuer-krw-cash.md) | 금액과 근거 검증 |
| [#194 전체 공시 목록을 최신 현금 조회에 연결](0194-shared-cash-listing.md) | 원천 연결 |
| [#192 이전 첨부 수정과 최신 현금 판정](0192-older-attachments.md) | 최신 원문 선택 |
| [#191 점으로 쓴 공시 표지 날짜](0191-native-period-dates.md) | 원문 검증 |
| [#188 전체 공시 목록과 법인별 목록 대조](0188-market-listing-comparison.md) | 실행 검증 |
| [#158 현금 조사 저장·재개](0158-cash-checkpoint.md) | 원천·진행 저장 |
| [#156 확정 조건의 수집·엑셀 연결](0156-intake-cash-execution.md) | 입력·실행 연결 |
| [#154 자연어 조회 조건 확인](0154-query-intake.md) | 입력·질문 연결 |
| [#152 원문 셀 선택 검수](0152-cash-cell-review.md) | 현금 해석 연결 |
| [#150 저장 실행 기록 관측](0150-execution-observation.md) | 관측·실행 경로 |
| [#148 소수 법인 실제 API 검증](0148-live-sample-api.md) | 실제 연결 평가 |
| [#146 최신·일괄 API 연결](0146-survey-financial-api.md) | API 실행 연결 |
| [#144 API 금액 충돌 보류](0144-api-conflict-review.md) | 기존 금액 원칙 준수 |
| [#143 공식 재무 API 현금 조회](0143-cash-financial-api.md) | API 현금 실행 |
| [#141 공시·법인과 실행 명령 분리](0141-collection-packages.md) | 코드 구조 |
| [#139 현금 내부 패키지 정리](0139-cash-package.md) | 코드 구조 |
| [#137 법인 자체 범위로 현금 조회](0137-corporate-own-basis.md) | 현금 조회 |
| [#135 저장된 해석 응답의 현금 검증·엑셀 연결](0135-recorded-cash-replay.md) | 실행 연결·재생 |
| [#134 목표·결정·검증 중심의 관리 홈](0134-dashboard-home.md) | 관리 화면 개편 |
| [#132 공시 읽기 도구의 실제 격리](0132-reader-isolation.md) | 컨테이너 실행 경계 |
| [#131 현재 환경의 읽기 전용 적용 가능 범위](0131-native-reader-permissions.md) | 실행 환경 조사 |
| [#129 긴 공시 분할 전달과 새 원문 검증](0129-native-source-evaluation.md) | 전달 보강·평가 |
| [#128 기존 서브에이전트 원문 해석](0128-native-subagents.md) | 네이티브 연결 |
| [#127 공시 해석과 코드 검증의 경계](0127-interpretation-boundary.md) | 해석 계약·검증 |
| [#125 전체 명부와 두 법인 실제 대조](0125-universe-cash-live.md) | 실제 연결 검증 |
| [#124 명부 동시 처리 연결](0124-universe-profile-pool.md) | 공통 수집 성능 |
| [#123 공개 20개 법인 속도 비교](0123-profile-speed-sample.md) | 성능 조사 |
| [#122 기업개황 속도 비교](0122-profile-speed-probe.md) | 성능 조사 |
| [#111 모집단 조회와 통합 엑셀](0111-cash-survey.md) | 일괄 실행 |
| [#109 저장 수집 파일의 조회 실행](0109-cash-bundle-runner.md) | 실행 연결 |
| [#107 최신 공시 선택 추가 검증](0107-latest-cash-evaluation.md) | 추가 법인 평가 |
| [#106 최신 유효 공시에서 현금 선택](0106-latest-valid-cash.md) | 최신 원문 선택 |
| [#105 전체 유형 공시 이력 수집](0105-filing-history-collection.md) | 공시 이력 수집 |
| [#104 전체 XML 정정표·현금 셀 바인딩](0104-native-correction-binding.md) | 실제 원문 연결 |
| [#103 지정 접수번호 원문 수집](0103-exact-receipt-collection.md) | 원문 수집 |
| [#102 실제 본문 관계·정정표 대조](0102-correction-web-observation.md) | 정정 근거 관측 |
| [#100 실제 공시 기간 후보·기준일 선택](0100-cash-report-candidates.md) | 현금 요청 실행 연결 |
| [#99 근거 재무상태표 바로 열기](0099-cash-table-link.md) | 근거 접근 |
| [#97 참고 파일과 같은 엑셀 배치](0097-workbook-reference-layout.md) | 출력 서식 |
| [#96 엑셀 왼쪽 정렬·10포인트](0096-workbook-style.md) | 출력 서식 |
| [#93 M1 지정 공시 현금 실행](0093-cash-report-slice.md) | 원문 실행 연결 |
| [#91 정정 전후 현금 비교](0091-correction-cash-comparison.md) | 정정 셀 비교 |
| [#89 원본·정정 근거 대조](0089-correction-evidence.md) | 공통 수집 계약 |
| [#87 상장법인 실제 연결 검증](0087-listed-live-check.md) | 실제 API 검사 |
| [#85 실행일 상장법인 연결](0085-listed-universe.md) | 공통 수집 |
| [#83 공통 공시 목록 수집](0083-disclosure-list.md) | 공통 수집 |
| [#81 예외 처리·새 우회 검사](0081-quality-guards.md) | 품질 검사 |
| [#79 에이전트 작업 진입점](0079-agent-entrypoint.md) | 개발 지침 |
| [#77 대시보드 기능별 폴더](0077-dashboard-features.md) | 코드 구조 |
| [#75 문서 폴더 정리](0075-docs-layout.md) | 문서 구조 |
| [#73 완료 근거와 개입·문제 확인](0073-work-results.md) | 관리 화면 |
| [#71 GitHub 조회 실패 시 저장본으로 배포](0071-build-snapshot-fallback.md) | 관리 화면 |
| [#68 외화 공시 등을 미결로 두기](0068-deferred-foreign-currency.md) | 명세 |
| [#70 최신 GitHub 상태 확인](0070-dashboard-live-state.md) | 관리 화면 |
| [#66 12월이 아닌 결산 법인 평가](0066-non-december-evaluation.md) | 평가 |
| [#63 12월이 아닌 결산 법인 수집](0063-fiscal-month-collection.md) | 평가 도구 |
| [#65 정정 전체 자료와 정답](0065-correction-case.md) | 개발용 사례 |
| [#62 원본·정정공시 조사](0062-correction-linking.md) | 조사·명세 |
| [#60 계정명 앞의 목차 기호 읽기](0060-leading-item-numbers.md) | 조회 기능 |
| [#53 현금 표 추출 두 번째 평가](0053-cash-table-second-evaluation.md) | 평가 |
| [#48 조회 시점과 허용 개월](0048-query-time-options.md) | 명세 |
| [#46 공통 조회 정책](0046-common-query-policy.md) | 명세 |
| [#54 공시 후보의 범위와 근거](0054-disclosure-candidates.md) | 조회 기반 |
| [#51 조회 입력과 날짜 선택](0051-query-contract.md) | 조회 기반 |
| [#49 DART 원문 표 칸과 주석 번호 읽기](0049-dart-cells-and-note-labels.md) | 조회 기능 |
| [#45 현금 표 추출 첫 평가](0045-cash-table-evaluation.md) | 평가 |
| [#43 평가용 여러 법인 공시 수집](0043-evaluation-collection.md) | 평가 도구 |
| [#28 재무상태표에서 현금 금액 읽기](0028-cash-table.md) | 조회 기능 |
| [#30 docs에서 대시보드 상태 만들기](0030-dashboard-sync.md) | 대시보드 |
| [#33 올인원 조회 유형 명세](0033-query-types.md) | 명세 |
| [#34 이슈가 먼저 닫히지 않게 막기](0034-issue-autoclose.md) | 작업 절차 |

## 언제 써야 하나요?

**기능·명세 PR에는 필수입니다.** CI(scripts/check_briefing_required.py)가 PR에서 바뀐 파일을 보고 판단합니다.

- 기능 PR: `src/` 아래 파일을 바꾼 PR
- 명세 PR: 아래 문서 중 하나를 바꾼 PR
    - docs/specs/requirements.md
    - docs/specs/query-types.md
    - docs/specs/common-query-contract.md
    - docs/specs/disclosure-list.md
    - docs/specs/listed-universe.md
    - docs/specs/correction-evidence.md
    - docs/specs/correction-cash-comparison.md
    - docs/specs/cash-report-slice.md
    - docs/specs/cash-query-contract.md
    - docs/specs/cash-table-extraction.md
    - docs/specs/amounts.md
    - docs/specs/output-example.md

그 밖의 PR(테스트만, 대시보드, CI, 작업 절차 문서)은 필요하면 씁니다. 이동 전 명세 경로의 삭제도 검사 대상으로 유지합니다. 대상 PR이 이 폴더에 `PR번호 네 자리-주제.md` 브리핑을 추가하지 않으면 필수 검사 code-quality가 실패합니다. PR 번호는 PR을 연 뒤에 정해지므로, PR을 열고 브리핑을 같은 PR에 커밋으로 추가합니다.

## 양식

date는 브리핑 작성일입니다. 과거 PR을 나중에 요약했다면 그 PR의 병합일과 다를 수 있습니다.

파일 이름은 `PR번호 네 자리-주제.md`입니다. 맨 위에 메타데이터를 두고, 아래 일곱 칸을 이 순서로 씁니다. 해당 내용이 없으면 칸을 지우지 말고 "없음"과 이유를 적습니다.

```yaml
---
pr: 28          # PR 번호
issue: 19       # 관련 이슈 번호. 없으면 null
date: 2026-11-23  # 작성일. 대상 PR의 병합일과 구분합니다
stages: [D]     # 상태가 바뀐 처리 흐름 단계 ID. 없으면 []
---
```

| 칸 | 쓰는 내용 |
|---|---|
| 한 줄 요약 | 이 작업으로 무엇이 달라졌는지 한두 문장. 한계가 크면 함께 씁니다 |
| 지도에서의 위치 | [처리 흐름 지도](../system-status.md)에서 상태가 바뀐 단계. 바뀐 단계가 있으면 Mermaid로 강조합니다 |
| 무엇이 달라졌나 | 사용자가 보는 변화. 기능이면 입력과 결과 예시, 명세·절차면 전과 후 |
| 누가 무엇을 정했나 | 사용자나 이슈에서 정한 것과, 구현 중 에이전트가 새로 정한 것을 나눕니다 |
| 확인해 주세요 | 사용자가 판단할 것만 1~3개. 왜 판단이 필요한지 함께 씁니다 |
| 확인한 것과 못 한 것 | 검사·근거로 확인한 것과 확인하지 못한 것을 나란히 둡니다 |
| 근거 | PR, 이슈, 코드, 테스트, 기준 문서 링크 |

## 쓸 때 지킬 것

- **에이전트가 정한 것을 숨기지 않습니다.** 이슈에 없던 제한값, 거절 조건, 새 절차는 작아도 적습니다. 사람이 놓치기 가장 쉬운 부분입니다.
- **"확인해 주세요"에는 아직 미결인 사용자 판단만 둡니다.** 없으면 없음과 이유를 씁니다. 위임한 생성·검사·작업 관리나 이미 정해진 내용을 다시 묻지 않습니다. 구현 제한을 적을 때도 에이전트가 정한 현재 지원 범위와 사용자가 정한 도메인 정책을 구분합니다.
- **숫자는 원본에서 옮깁니다.** 금액과 테스트 수는 PR과 테스트 결과에 있는 값을 씁니다.
- **지도 강조는 메타데이터와 같아야 합니다.** `stages`에 적은 단계만 `changed`로 칠합니다.

## 브리핑 확인과 생성 검사

이 목록이나 해당 PR에서 작업 브리핑을 확인합니다. dashboard/scripts/briefings.mjs가 브리핑을 읽어 dashboard/src/generated/briefings.json을 만들고, CI에서 형식과 생성물 일치를 검사합니다.

브리핑을 추가하거나 고치면 dashboard에서 `npm run docs:generate`를 실행하고 생성 파일을 함께 커밋합니다. 화면에 표시할 수 있는 형식은 문단, 목록, 표, 굵은 글씨 한 줄 제목, 인라인 코드, 링크입니다. 링크는 docs 문서와 이 저장소의 GitHub 주소만 허용합니다. HTML, 이미지, 다른 주소의 링크가 있으면 생성이 실패합니다.

## CI가 확인하는 것

tests/tooling/test_docs_consistency.py가 메타데이터 형식, 일곱 칸의 순서, `stages`가 처리 흐름 지도에 있는 단계인지, 지도 강조와 `stages`가 같은지를 확인합니다. 문서 사이트 빌드는 목차에 없는 브리핑을 실패로 처리합니다. 필수 검사 code-quality의 `npm run docs:check`는 브리핑과 화면 데이터가 다르거나 화면에 표시할 수 없는 형식이 있으면 실패합니다. 요약 내용이 PR과 같은 뜻인지는 확인하지 못합니다.

- [PR #113: Python 테스트의 미실행 분기 확인](0113-python-coverage.md)

- [PR #115: 최신 공시의 잘못된 입력 거절 확인](0115-latest-cash-guards.md)

- [PR #117: 실제 소수 법인 수집부터 엑셀까지 확인](0117-small-cash-e2e.md)

- [PR #119: 같은 날 원천 재사용과 수집 재개](0119-sample-source-reuse.md)

- [PR #120: 현재 명부와 제한 현금 수집 연결](0120-universe-cash-run.md)

- [PR #160: 긴 검색 기간의 이력 예산](0160-history-budget.md)

- [PR #162: 최신 현금의 관련 원문 우선 수집](0162-latest-source-scope.md)

- [PR #163: 새 현금 실제 사례와 단위 메모](0163-new-cash-evaluation.md)

- [PR #165: DART 응답에 따른 중단](0165-provider-stop.md)

- [PR #167: 원문 링크 검증 공통화](0167-viewer-verification.md)

- [PR #169: 현금 코드의 역할과 경계](0169-cash-role-boundaries.md)

- [PR #171: 에이전트가 DART 업무를 수행하는 방향](0171-agent-led-work.md)
- [PR #174: 공시 목록과 지정 원문을 가져오는 도구](0174-filing-tools.md)
- [PR #180: 선택한 공시를 원문과 현금 검증으로 전달](0180-filing-selection-handoff.md)
- [PR #176: 실행 경로와 시스템 지도](0176-dashboard-execution-map.md)
