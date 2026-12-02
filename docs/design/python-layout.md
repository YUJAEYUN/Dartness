# Python 코드 구조

상태: 사용자 승인에 따라 현금 내부 모듈을 먼저 묶었습니다. 프레임워크·새 의존성·플러그인 엔진을 추가하지 않습니다. 폴더 위치는 탐색을 돕는 것이며 모든 의존성 경계를 자동으로 강제한다는 뜻은 아닙니다.

## 현재 위치

```text
src/dartness/
├── cash/
│   ├── contract.py        # 현금 요청·값·보류 계약
│   ├── table.py           # 선택한 현금 표 추출
│   ├── interpretation.py  # 원문 선택을 현금 검사에 연결
│   ├── candidates.py      # 보고서별 재무 기준일 후보
│   ├── result.py          # 지정 공시 결과
│   ├── snapshot.py        # 요청 시점에 맞는 후보 선택
│   ├── latest.py          # 수집 이력의 유효 공시 선택
│   ├── survey.py          # 여러 법인 결과 통합
│   ├── universe.py        # 전체 명부와 제한 원문 수집 연결
│   ├── viewer.py          # 현금 표의 직접 링크 확인
│   └── workbook.py        # 고정 양식 엑셀
├── cash_report.py         # 기존 지정 공시 실행 명령·처리 연결
├── cash_bundle_runner.py  # 기존 저장 자료 실행 명령
├── universe_cash_runner.py # 기존 제한 모집단 실행 명령
└── ...                    # 공통 수집·법인·정정·해석 지원
```

기존 cash_ 접두사를 폴더로 표현하며 파일 이름을 줄였습니다. 예를 들어 cash_table은 cash.table, latest_cash는 cash.latest입니다. 내부 import는 새 경로를 사용합니다. cash/__init__.py는 모듈을 한꺼번에 가져오지 않습니다.

## 유지하는 실행 방법

기존 python -m dartness.cash_report, python -m dartness.cash_bundle_runner, python -m dartness.universe_cash_runner 명령은 유지합니다. 입력·JSON·엑셀·실패 처리·예산도 유지합니다. 이 첫 정리는 내부 import 경로를 바꾸며 옛 내부 모듈 경로를 호환 별칭으로 남기지는 않습니다.

```mermaid
flowchart TD
    A[기존 실행 명령] --> B[cash 패키지]
    B --> C[공통 공시·법인·정정 처리]
    B --> D[공통 해석 입력·응답 검사]
    B --> E[금액·조회 계약]
```

그림은 주요 사용 관계이며 완전한 의존성 그래프가 아닙니다. cash.latest와 cash.universe는 기존 cash_report 처리 연결을 재사용합니다. 따라서 현재 cash 패키지가 모든 상위 실행 코드로부터 독립됐다고 주장하지 않습니다. cash_report의 명령행과 처리 함수 분리는 후속으로 검토합니다.

## 함께 맞추는 경로

- 테스트 import와 monkeypatch 대상은 이동한 모듈을 가리킵니다. 테스트·fixture 파일과 기존 정답은 이동하거나 변경하지 않습니다.
- 뮤테이션 대상은 같은 추출기의 새 위치 src/dartness/cash/table.py입니다. 대상 범위나 성공 기준을 줄이지 않습니다.
- 기존 해석 아키텍처 검사는 그대로 유지합니다. 이번 이동만을 위해 검사 허용 범위를 늘리지 않습니다.
- 현재 문서·위키 참조와 생성 화면 자료를 갱신합니다. 과거 평가의 실행 시점 경로는 당시 커밋 링크로 보존합니다. 원문·실행 증거 JSON의 경로/해시는 당시 관측 기록이므로 소급 변경하지 않습니다.

## 다음 정리

공통 수집·법인 처리·해석 지원은 실제 의존성을 확인해 별도 변경으로 묶습니다. 기존 실행 명령을 정리할 때는 사용 경로와 호환성을 먼저 확인합니다. TRY·미국채권·주식보상 등의 빈 패키지를 미리 만들지 않습니다. 새 업무의 구현이 생길 때 필요한 패키지만 추가합니다.
