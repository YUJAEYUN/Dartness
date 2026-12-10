# 확정한 현금 조건으로 실행하기

기준은 [실행 연결 계약](../specs/intake-cash-execution.md)입니다. 기존 Codex·Claude Code가 [조건 확인](query-intake.md)을 마친 뒤 아래 설정을 만들고 기존 실행기를 호출합니다. 새로운 에이전트 루프나 웹 채팅은 없습니다.

## 준비할 것

- `intake`: question 결과 전체가 아니라 그 안의 `draft` 객체입니다. 실제 사용자 응답을 answers에 반영한 query-intake-v1 원본을 전달합니다. conditions_complete 상태를 복사하는 것만으로 실행되지 않습니다.
- `execution`: 기존 상한 안의 운영 예산과 필요할 때 확인된 법인별 재무 명칭입니다. 금액·시점·범위·검토 옵션은 넣지 않습니다. 이 옵션은 intake에서만 가져옵니다.
- `HISTORY_START`: 공시 검색 시작일입니다. 사용자 조건에서 허용한 가장 이른 재무 기준일보다 늦으면 실행 전에 거절합니다. 실행일까지의 공시를 기존 수집기가 기간별로 나눠 검색합니다.
- 기존 `DART_API_KEY`와 비어 있는 `OUTPUT_DIR`. 키를 입력 JSON에 넣지 않습니다.

아래는 **합성 사용 예시**입니다. 입력값은 추천 기본값이나 실제 승인된 대량 실행 예산이 아닙니다.

```json
{
  "intake": {
    "contract_version": "query-intake-v1",
    "request": "현금및현금성자산 500억원 이상인 기업 찾아줘",
    "extracted": {
      "query_type": {"value": "cash", "quote": "현금및현금성자산"},
      "operator": {"value": "gte", "quote": "이상"},
      "minimum_krw": {"value": "50000000000", "quote": "500억원"}
    },
    "answers": {"mode": "latest", "max_age_months": 12},
    "unresolved": []
  },
  "execution": {
    "max_api_requests": null,
    "max_web_requests": null,
    "max_companies": 2,
    "max_reports_per_company": 8,
    "basis_by_corp": {},
    "profile_workers": 1
  }
}
```

`answers`의 최신/12개월은 실제 사용자 응답이 있을 때만 채웁니다. `financial_api_business_year`를 execution에 명시하면 기존 공식 재무 API 연결을 사용하며 총 API 예산 안에서 처리합니다. 생략하면 기존 원문 경로입니다. 연결 범위에서 확인된 basis가 없다면 기존 동작대로 확인 필요를 보존합니다.

최신 현금 조회에서 전체 공시 목록을 한 묶음으로 받아 시험하려면 `execution.shared_listing`을 `true`로 설정합니다. 이 시험은 체크포인트를 선택하지 않은 실행에서 지원합니다. 결과의 `shared_listing`과 `raw/`에서 실제 요청 내역과 원본 페이지를 확인할 수 있습니다. [공유 목록 계약](../specs/universe-cash-run.md#shared-market-listing)

## 실행 전 날짜와 조건 확인

에이전트가 기존 실행기와 같은 설정으로 아래 명령을 호출합니다. 예시 실행일과 검색 시작일은 실제 확인한 날짜로 바꿉니다.

```bash
PYTHONPATH=src python -m dartness.query_intake_cli \
  --execution-config /tmp/cash-run.json \
  --executed-at 2026-12-04T09:00:00+09:00 \
  --history-start 2025-12-04 \
  --output /tmp/cash-preview.json
```

결과에서 `conditions`의 금액·범위·기본값 출처, `confirmed_dates`의 허용 재무 기준일, `filing_search`의 실제 공시 검색 날짜, `execution_limits`의 상한을 보여줍니다. 런타임은 사용자 확인을 받은 뒤 같은 조건과 검색 시작일로 수집을 시작합니다. `execution_plan_checked`는 이 설정을 코드로 검사한 상태입니다. 검사에는 DART 호출이나 키가 필요하지 않습니다.

## 현재 런타임에서 실행

에이전트는 위 JSON을 `/tmp/cash-run.json` 같은 작업 파일에 저장하고 기존 `dartness.universe_cash_runner`를 실행합니다. 키가 있는 실행 환경에서 다음처럼 파일 값을 구조화된 환경 변수로 전달할 수 있습니다.

```python
import os
import subprocess
import sys
from pathlib import Path

config = Path("/tmp/cash-run.json").read_text()
env = os.environ.copy()
env.update(
    UNIVERSE_CASH_CONFIG=config,
    HISTORY_START="2025-12-04",  # 위에서 검사한 공시 검색 시작일
    OUTPUT_DIR="/tmp/cash-result",  # 기존 파일이 없는 경로
    PYTHONPATH="src",
)
subprocess.run([sys.executable, "-m", "dartness.universe_cash_runner"], env=env, check=True)
```

실제 실행은 수집 요청을 소비합니다. 환경에 키가 없으면 임의로 다른 API를 연결하지 않습니다. 현재 Cloud 세션에는 DART 키를 두지 않고 사용자가 등록한 GitHub Secret을 기존 수동 workflow에서 사용할 수 있습니다.

## GitHub에서 실행할 때

기존 `Collect DART filings` workflow의 `collection_mode=universe_cash`, `universe_cash_config=위 JSON 문자열`, `history_start=검색 시작일`을 사용합니다. 새 입력란·새 권한·자동 실행을 추가하지 않았습니다. 현재 10개 입력 한도 때문에 기존 JSON에 두 구역을 넣었습니다. 나머지 연간 수집용 stock_codes/business_year 기본값이 현금 요청 조건을 덮어쓰지는 않습니다.

workflow는 공개 평가 자료만 대상으로 기존 데이터 브랜치에 결과를 보관합니다. 내부 고객 요청·비밀값·개인정보를 입력하지 않습니다. 실제 전수·고비용 실행은 합의한 예산을 확인하고 수행합니다. 이 가이드를 추가했다고 실제 조회를 실행한 것은 아닙니다.

## 결과 읽기

- `report.json`: 기존 전체 법인 목록·충족/미충족/확인 필요/미처리 수와 요청/실제 시점·원문 근거를 보존합니다. `intake`에는 조건 출처, 기준일, 공시 검색 날짜, 운영 상한과 입력 해시가 있습니다.
- `matches.xlsx`: 기존 세 열·왼쪽 정렬·10pt, 확인된 충족 법인만 출력합니다. include_review=true이면 확인 필요/미처리 법인을 별도 시트에 제공합니다.
- `progress.json`, `raw/`: 기존 호출 횟수·실패·수집 원천입니다. 다른 계정 금액이나 0원으로 보류를 대체하지 않습니다.

종료 코드0은 한도 내 실행과 출력 성공입니다. `all_targets_processed=false`나 미처리가 있으면 전체 상장법인 조사가 끝난 것이 아닙니다. 최대10개 원문 처리 상한·전수 재개·원문 셀 에이전트 자동 연결·다른 네 유형은 남아 있습니다. 새 실제 공시 정확도와 실제 Excel 앱 표시까지 검증했다고 해석하지 않습니다.

같은 조사 실행의 저장·다음 배치 재개는 [체크포인트 안내](cash-checkpoint.md)에서 찾습니다. 기존 비체크포인트 실행의 한도·출력은 유지합니다.

## 고정된 검증용 횟수 제한 없이 실행

API/웹 한도 필드는 생략하지 않고 null로 지정하면 DART의 한도·인증·점검·전송 응답을 보고 중단합니다. 양수를 쓰면 사용자가 정한 추가 중단 예산입니다. null이 키의 일일 한도를 늘리거나 무제한 실행을 보장하지 않습니다. 배치10·보고서8·시간·메모리·저장·같은 날짜/코드/해시 조건은 유지합니다. 전체 호출·실패 요청 계수도 보존합니다.

명부 완성 뒤의 제공기관 중단은 stop_reason과 미처리 법인을 포함한 report.json·부분 엑셀·stopped:원인 진행 기록을 남기고 CLI 종료2입니다. 종료0의 기존 제한 실행도 전수 완료를 뜻하지 않습니다. 명부 미완성 중단은 성공 보고서/엑셀을 만들지 않고 failed:원인·원시 요청/체크포인트를 남기며 종료1입니다. 마지막 부분 저장도 디스크/시간 오류에서는 보장하지 않으며 자동 재시도하지 않습니다.
