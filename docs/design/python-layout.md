# Python 코드 구조

상태: 사용자 승인에 따라 현금·공시·법인 코드를 패키지로 묶고 재사용 처리와 실행 명령을 분리했습니다. 프레임워크·새 의존성·플러그인 엔진을 추가하지 않습니다.

## 현재 위치

```text
src/dartness/
├── cash/                 # 현금 계약·추출·선택·엑셀
│   ├── financial_api.py  # 공식 API 현금 추출·원문 fallback
│   ├── report.py         # 지정 공시 처리 함수
│   ├── contract.py
│   ├── table.py
│   ├── interpretation.py
│   ├── candidates.py
│   ├── result.py
│   ├── snapshot.py
│   ├── latest.py
│   ├── survey.py
│   ├── universe.py
│   ├── viewer.py         # 뷰어 표·금액 검증과 공식 통신
│   ├── viewer_result.py  # 두 실행 경로의 링크 연결·API 충돌 정책
│   └── workbook.py
├── disclosures/          # 공시 통신·목록·이력·원문
│   ├── client.py         # 제한된 공식 API 통신·XML/ZIP 검사
│   ├── listing.py
│   ├── history.py
│   ├── collection.py     # 공시 이력 수집
│   ├── receipts.py       # 지정 접수번호 원문 수집
│   ├── bundle.py         # 저장 수집 자료 읽기
│   ├── document.py       # 전체 원문 메타데이터
│   ├── section.py        # 원문 재무 구역 확인
│   └── viewer.py         # 공통 목차 위치 읽기
├── companies/            # 법인 명부·기업개황 동시 처리
│   ├── universe.py
│   └── profile_pool.py
├── cash_report.py        # 기존 지정 공시 실행 명령
├── cash_bundle_runner.py # 기존 저장 자료 실행 명령
├── universe_cash_runner.py # 기존 제한 모집단 실행 명령
├── dart_smoke.py         # 기존 수집 확인 실행 명령
└── ...                   # 정정 처리·공통 해석 지원·기타 실행 명령
```

현금 내부의 cash_ 접두사를 폴더로 표현하며 파일 이름을 줄였습니다. 공통 공시·법인 기능도 같은 방식으로 묶었습니다. 각 __init__.py는 모듈을 한꺼번에 가져오지 않습니다.

## 유지하는 실행 방법

기존 python -m dartness.cash_report, python -m dartness.cash_bundle_runner, python -m dartness.universe_cash_runner, python -m dartness.dart_smoke와 나머지 수집/검사 명령은 유지합니다. 입력·JSON·엑셀·실패 처리·예산도 유지합니다.

현금 처리 함수는 cash.report.inspect_cash_report에, 공통 통신과 ZIP/XML 검사는 disclosures.client에 있습니다. 재사용 코드는 실행 명령 모듈을 거치지 않고 이 위치에서 가져옵니다. 기존 cash_report.inspect_cash_report와 dart_smoke의 CollectionError/Fetch/fetch_bytes/read_archive는 명시적 재노출로 유지합니다. 이동한 다른 내부 모듈은 새 import 경로를 사용하며 옛 내부 모듈 전체에 호환 별칭을 만들지는 않습니다.

```mermaid
flowchart TD
    A[기존 실행 명령] --> B[cash 처리]
    A --> C[disclosures 공통 수집]
    B --> C
    B --> D[companies 법인 명부]
    D --> C
    B --> E[공통 정정·해석·금액 검사]
```

그림은 주요 사용 관계이며 완전한 의존성 그래프가 아닙니다. 원문 재무 구역은 현금 범위 타입을, 저장 묶음은 기존 정정 관측 코드를 참조하는 등 공통 패키지와 업무 타입의 결합은 남아 있습니다. 이 변경으로 완전한 계층 분리를 주장하지 않습니다.

## 자동으로 지키는 경계

재사용 cash/disclosures/companies 패키지에서 검사에 지정한 수집·조회 실행 명령 8개를 직접 import하는 회귀를 tests/test_package_boundaries.py로 차단합니다. 일반 import·상대 import와 from dartness import 형식을 검사하며, 모든 동적 import나 런타임 도구 권한을 통제하는 보안 경계는 아닙니다. subagent_handoff처럼 명령과 재사용 전달 함수를 함께 가진 공통 해석 지원은 이 금지 목록에서 제외하며 후속 정리 대상입니다. 기존 해석 응답 검사와 원문 전달의 아키텍처 검사도 그대로 유지합니다.

## 함께 맞추는 경로

- 테스트 import와 monkeypatch 대상은 해당 코드의 실제 위치를 가리킵니다. 테스트/fixture 위치와 기존 정답은 변경하지 않습니다.
- 뮤테이션 대상은 같은 추출기 src/dartness/cash/table.py입니다. 대상 범위나 성공 기준을 줄이지 않습니다.
- 현재 문서·위키 참조와 생성 화면 자료를 갱신합니다. 과거 평가의 실행 시점 경로는 당시 커밋 링크로 보존합니다. 원문·실행 증거 JSON의 경로/해시는 당시 관측 기록이므로 소급 변경하지 않습니다.

## 다음 정리

공통 정정·해석 지원은 실제 의존성을 확인해 별도 변경으로 묶습니다. 미래 기능을 위한 빈 폴더나 만능 utils는 만들지 않습니다. 새 업무의 구현이 생길 때 필요한 패키지만 추가합니다. 구조 정리가 전수 조회·모델 정확도·전체 에이전트 권한 격리 완료를 의미하지 않습니다.

## 원문 링크 검증의 공통 처리 {#viewer-result}

cash.viewer_result.attach_verified_viewer는 지정 공시 명령과 일괄 조사에서 검증기 선택·API 금액 충돌·일반 검증 실패를 같은 방식으로 처리하고 보고서와 API 감사 결과를 동기화합니다. 금액 충돌은 기존 계약대로 금액 없는 보류이며 일반 링크 실패는 확인한 금액을 유지합니다. 함수는 전달받은 구간 읽기 함수를 사용하며 입력 경로·네트워크 구현·파일 저장·검증 대상 선택은 호출부에 둡니다. 파일 오류와 제공기관 중단은 호출부로 전파합니다.

기본 지정 공시는 충족 값만, API 성공 경로는 충족·미충족 모두 검증하는 기존 차이를 유지합니다. 일괄 조사의 원문 본문 개수 검사와 저장 API의 별도 범위 증명도 유지합니다. tests/test_viewer_path_regression.py의 두 경로48사례와 tests/test_viewer_result.py의 경계 검사가 기존 동작을 확인합니다.

## 역할별 재배치 — 진행 중

2026-12-07 사용자가 결과·근거 타입 분리, 공통 공시의 현금 의존성 제거, cash/extraction·verification·workflows 배치를 승인했습니다. 파일 이동 전 의존성을 정리하고 기존 실행 명령·금융 값·실패·감사·엑셀 계약을 유지합니다. 코드·테스트·탐색 지도·구조 검사로 확인하며 최종 경로는 같은 변경에서 갱신합니다. 진행 근거는 이슈 #168과 연결 PR입니다.
