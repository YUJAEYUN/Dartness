# 현금 조사를 저장하고 이어받기

[저장·재개 계약](../specs/cash-checkpoint.md)이 기준입니다. 기존 [조건 실행 안내](intake-cash-execution.md)의 intake/execution JSON에 아래 운영 옵션을 추가합니다. 조회 조건·금융 판단·보고서당 한도는 그대로입니다.

## 처음 실행

execution에 `"checkpoint": {}`를 넣으면 OUTPUT_DIR 아래 checkpoint/를 만듭니다. 기존 파일이 없는 새 출력 경로를 사용합니다.

```json
{
  "max_api_requests": null,
  "max_web_requests": null,
  "max_companies": 2,
  "max_reports_per_company": 8,
  "basis_by_corp": {},
  "checkpoint": {}
}
```

이는 형식 예시이며 실제 호출 예산 승인이나 실제 실행 기록이 아닙니다. 기존처럼 사용자의 시점/개월 수·금액 등은 intake에서만 가져옵니다. 새 실행에 REUSE_DIR를 넣거나, 재개 옵션 없이 이전 자료를 전달하면 거절합니다.

- checkpoint/checkpoint.json: 조건·코드·날짜·원천 참조와 누적 API/웹 예약 수
- checkpoint/blobs/: 해시 이름의 원천 파일. 임의로 수정하거나 골라 삭제하지 않습니다.
- 표준 출력의 `cash-checkpoint-sha256=...`: 저장 완료한 내용의 영수증. 호출자가 별도로 보존합니다.
- report.json/progress.json의 checkpoint: 마지막으로 기록한 해시·원천 준비 수·이번 시도/누적 요청 예약 수

원천 저장 완료를 금액 검증 완료라고 표시하지 않습니다. 최종 금액은 매번 기존 원문/날짜/범위/단위/정정 검사로 계산합니다. 체크포인트를 쓰지 않으면 기존 실행 동작과 한도가 유지됩니다.

## 이어받기

새 OUTPUT_DIR를 지정하고 REUSE_DIR에는 이전 **출력 폴더**를 넣습니다. execution에는 실제로 보존한 마지막 해시를 전달합니다.

```json
"checkpoint": {"resume_sha256": "별도로 보존한 64자리 SHA-256"}
```

예시 문구 대신 실제 소문자 16진수64자리를 사용합니다. 임의의 자기 해시를 다시 계산해 맞추거나 현재 저장 폴더에서 읽은 값을 검증 없이 승인하지 않습니다. 해시가 맞지 않거나 마지막 영수증이 없다면 저장/로그를 확인해야 하며 자동 채택하지 않습니다. 새 출력 폴더로 복사·재검증하므로 이전의 금융 원천을 덮어쓰지 않습니다. 원본에는 중복 사용 방지용 consumed.json이 기록됩니다. 이후에는 그 자식의 출력과 새 해시로 이어받습니다.

같은 한국 날짜·조건·제품 코드만 이어받을 수 있습니다. 날짜가 바뀌면 새로운 조사가 필요합니다. 돈/시점/범위/검색 시작일/보고서 상한·확인된 재무 명칭·API 사업연도가 바뀌어도 재개하지 않습니다. API/웹/배치법인 수·동시 처리 수는 명시적으로 조정할 수 있지만 기존 상한과 누적 사용량을 유지합니다.

예를 들어 첫 배치에서 세 법인 중 한 곳 원천이 저장됐다면 다음에는 남은 곳을 골라 수집합니다. 앞의 원문을 다시 다운로드하지 않고 저장 원천을 읽어 전체 결과를 재계산합니다. 요청을 시작하기 전에 예약하므로 요청 직전 강제 종료는 사용량을 보수적으로 셀 수 있습니다. 예산 소진·일시 본문 오류는 원천 완료로 굳히지 않으며 다음 배치에서 재시도할 수 있습니다.

## GitHub에서 이어받기

기존 Collect DART filings의 universe_cash 모드와 universe_cash_config 입력을 재사용합니다. `reuse_run_id`에 이전 데이터 실행번호를 넣고 execution.checkpoint.resume_sha256에 마지막 영수증을 넣습니다. 새 입력란이나 권한을 늘리지 않았습니다.

이전 data/dart-filings-실행번호를 읽고 원본 해시·조건·원천을 검사한 뒤, 기존 job token으로 원본 SHA에 대응하는 단일 사용 참조를 생성합니다. 이미 사용된 원본은 DART 요청 전에 거절합니다. 최신 자식 실행으로만 이어받습니다. 중단 때에도 기존 수동 수집의 원격 보관 단계가 실행되지만 러너 강제 취소·원격 push 실패까지 보관 성공을 보장하지 않습니다. 단일 사용 참조만 생기고 자식 원격 자료가 없는 경우 자동 해제하지 않으며 실제 호출 기록 확인이 필요합니다.

공개 조건/공개 공시만 사용합니다. 데이터 브랜치·태그 생성은 실제 실행 시 일어나며 이번 합성 검사는 새 태그·실제 DART 호출을 만들지 않았습니다. 에이전트 전체 도구 격리나 원천의 진실성 인증 기능이 아닙니다.

## 결과와 남은 범위

종료 코드0은 한 배치 실행·출력 성공이며 전수 완료가 아닙니다. sources_saved/pending은 원천 단계, survey의 충족/미충족/확인 필요/미처리는 금융 결과입니다. 예산에 막힌 요청은 확인 필요 결과와 재시도할 원천이 함께 남을 수 있습니다. API/웹 실제 새 호출 기록과 누적 예약 수는 구분해 봅니다.

같은 실행의 원천은 원래 관측 시각을 유지하며 원본 명부 작성 시점 이후 새 공시/상장 변경을 실시간 반영한다고 보장하지 않습니다. 날짜 넘는 재개·명부 작성 도중의 세부 재개·전수 시간/신규 정확도·실제 원격 복구 평가는 후속입니다. 오래된 실행과 새 실행의 숫자를 섞어 최신 결과로 표시하지 않습니다.

## 고정된 검증용 횟수 제한 없이 실행

API/웹 한도 필드는 생략하지 않고 null로 지정하면 DART의 한도·인증·점검·전송 응답을 보고 중단합니다. 양수를 쓰면 사용자가 정한 추가 중단 예산입니다. null이 키의 일일 한도를 늘리거나 무제한 실행을 보장하지 않습니다. 배치10·보고서8·시간·메모리·저장·같은 날짜/코드/해시 조건은 유지합니다. 전체 호출·실패 요청 계수도 보존합니다.

명부 완성 뒤의 제공기관 중단은 stop_reason과 미처리 법인을 포함한 report.json·부분 엑셀·stopped:원인 진행 기록을 남기고 CLI 종료2입니다. 종료0의 기존 제한 실행도 전수 완료를 뜻하지 않습니다. 명부 미완성 중단은 성공 보고서/엑셀을 만들지 않고 failed:원인·원시 요청/체크포인트를 남기며 종료1입니다. 마지막 부분 저장도 디스크/시간 오류에서는 보장하지 않으며 자동 재시도하지 않습니다.

## 전수 검증의 다음 구간 실행

[전수 검증 계약](../specs/universe-cash-run.md#full-market-cash-slices)을 따릅니다. 첫 배치와 같은 `intake`와 `execution`에 아래 `slice`를 추가합니다. `execution.checkpoint`는 첫 실행 때 사용한 빈 객체로 두고, `reuse_run_id`에 첫 명부를 만든 실행 번호를 전달합니다.

```json
"slice": {
  "roster_sha256": "첫 실행 로그에서 확인해 보존한 원본 체크포인트 SHA-256",
  "start_index": 10,
  "max_batches": 10
}
```

첫 실행에서 법인코드 순으로 10곳을 모두 처리했다면 10부터 시작합니다. 결과의 `slice.json`에서 `next_index`와 처리 법인코드를 확인해 이어갑니다. 수집이 끊겨 판정이 남지 않은 법인은 위치를 앞당기지 않습니다. 판정·호출 수와 중단 사유는 엑셀·원천과 함께 저장합니다. 한 전수 검증의 구간은 순서대로 실행합니다.

다음 명령은 저장한 명부 안에서 금액 판정을 검사합니다. 이 단계만으로 전수 결과를 전달할 수 없습니다. 첫 실행의 결과 폴더, 별도로 보존한 체크포인트 해시, 공시 검색 시작일과 순서대로 보존한 후속 구간이 필요합니다.

```bash
PYTHONPATH=src python -m scripts.assemble_cash_evaluation --require-complete \
  --root /path/to/root-run --root-sha256 "$roster_sha256" \
  --history-start 2025-12-08 --output /path/to/new-results \
  /path/to/first-slice /path/to/second-slice
```

명령이 성공하고 `report.json`의 `assembly.decision_coverage`가 `complete_within_roster`인지 확인합니다. 요청한 조건과 실행일도 대조해야 합니다. [전수 확인 범위](../specs/universe-cash-run.md#complete-roster)는 고정한 명부에 한합니다.

구간이 겹치거나 빠졌으면 합치지 않습니다. 보류·미처리가 남아 있으면 종료 코드 1과 오류 사유, 검증된 건수를 확인합니다. 무결성 오류가 있으면 해당 건수도 사용하지 않습니다. 최종 파일은 만들지 않습니다.

진행 중인 자료를 내부에서 살펴볼 때만 `--require-complete`를 생략할 수 있습니다. 이때 보류·미처리가 남으면 `partial`, 모든 금액을 판정해도 `all_decided`로 표시합니다. 최신 공시와 관련 정정까지 다시 확인한 전수 검증과 구분합니다. 엑셀에는 금액을 확인한 충족 법인만 실리므로 그 파일만으로 전수 판정을 선언할 수 없습니다.

## 채팅과 엑셀의 전수 발행 {#m1-release}

[현금 M1 기준](../specs/universe-cash-run.md#m1-release)을 적용하는 진입점은 `scripts.release_market_cash`입니다. 현재 지원하는 조건은 실행일 상장법인, 법인별 최신 자료, 법인 자체 현금및현금성자산, 원화 하한입니다. 숫자는 요청에서 가져옵니다.

- `--root`와 `--previous`는 이번 실행과 직전 실행의 첫 배치 폴더입니다. 각 실행의 로그에서 따로 보존한 체크포인트 해시를 전달합니다. 어떤 실행이 직전인지 운영자가 이력에서 확인합니다. 더 오래된 명부를 대신 쓰지 않습니다.
- `--start`는 공시 검색 시작일, `--day`는 한국 실행일입니다. `--max-age-months`는 잔액 기준일의 허용 개월 수입니다. `--minimum-krw`는 원 단위 정수입니다. 실행 조건을 저장한 자료와 대조합니다.
- `--slice`는 후속 구간 폴더마다 순서대로 반복합니다. `--market`은 같은 관측일에 [전체 공시 목록을 수집한](filing-tools.md#market-window) 각 기간의 `windows/YYYY-MM/manifest.json`입니다. 시작일부터 실행일까지 빈 구간이나 중복이 없어야 합니다.
- `--closing`은 마지막 구간과 전체 목록을 모두 수집한 뒤 당일 하루치만 따로 조회한 목록입니다. 다른 날 보완한 자료와 원래 기록을 섞어 통과시키지 않습니다.

아래는 셸 배열에 위 경로를 담은 예입니다. 대소문자와 배열 순서를 확인합니다.

```bash
export PYTHONPATH=src
inputs=(--root "$ROOT" --pin "$PIN" --previous "$PREVIOUS" --previous-pin "$PREVIOUS_PIN"
        --day "$DAY" --start "$START" --max-age-months 12 --minimum-krw 50000000000
        --closing "$CLOSING")
for path in "${MARKET_WINDOWS[@]}"; do inputs+=(--market "$path"); done
for path in "${SLICES[@]}"; do inputs+=(--slice "$path"); done
python -m scripts.release_market_cash "${inputs[@]}" --audit-only
python -m scripts.release_market_cash "${inputs[@]}" --output "$NEW_OUTPUT"
```

`--audit-only`는 원문과 공시 이력을 대조해 재조사할 법인코드와 사유를 반환합니다. 미해결 항목이 있으면 종료 코드 2입니다. 진단이 통과해도 금액이나 엑셀을 최종 승인하지 않습니다. 명부와 원본 자체를 검증할 수 없으면 전체 검사를 중단합니다.

`--output`은 별도의 빈 경로를 사용합니다. 모든 자료가 맞고 금액과 위치를 검증한 경우에만 `release.json`과 최종 파일이 함께 생깁니다. 종료 코드 0과 `verified_market_cash` 상태를 확인하고 발행 당시의 해시와 파일이 같은지 검사합니다. 채팅에는 이 기록의 조회일·마감 시각·대상 수·충족 수를 사용합니다. 코드가 검사한 범위는 고정한 명부와 공시입니다. 임의로 복사한 파일이나 대화 자체를 차단하는 권한은 없습니다.

보류된 회사는 `review`의 사유에 따라 목록, 정정, 원본, 서로 다른 두 표, 금액 칸을 나눠 조사합니다. 화면과 ZIP이 모두 확인된 공개 자료만 기존 [독립 검토 절차](native-subagents.md#reader-permissions)로 넘깁니다. 운영 환경의 권한을 확인하지 못한 경우 원문 검토는 평가로 한정합니다. 답변만으로 금액을 덮어쓰지 않습니다. 코드가 원문과 다시 대조한 경우에만 [보류를 해제](../specs/cash-cell-review.md#hold-release)합니다.

### 에이전트가 찾은 위치 반영하기 {#agent-reviews}

먼저 보류 회사의 읽기 과제를 새 폴더에 만듭니다.

```bash
python -m scripts.prepare_cash_reviews --root "$ROOT" --root-sha256 "$PIN" \
  --history-start "$START" --output "$PACKETS" "${SLICES[@]}"
```

부모가 [두 세션의 답변](native-subagents.md)을 받아 `법인코드.json`으로 저장합니다. 진단과 발행 명령에 `--reviews "$REVIEWS"`를 추가합니다. 답변 폴더가 여러 개면 옵션을 반복합니다. 일반 통합 명령 `scripts.assemble_cash_evaluation`에서도 같은 옵션을 사용합니다.

통합 기록의 `agent_reviews`에서 검토한 회사 수, 확정한 회사 수, 답변 파일의 해시를 확인합니다. 이 기준을 적용하기 전에 수집한 저장본에는 필요한 XBRL 응답이 없을 수 있습니다. 이때 일반 통합에는 `not_captured`로 표시하고 전수 발행은 보류합니다.

### 마감 때 달라진 회사만 다시 조사하기

`scripts.recheck_market_cash.recheck_market_cash(run, bound, fetch=fetch, web=web, clock=clock)`는 같은 날 승인한 요청과 같은 명부·코드로 공시 목록이 달라진 회사만 조회합니다. 명부 자체가 불확실하거나 법인별 목록이 통째로 없으면 먼저 그 원인을 해결합니다.

- 한 번에 최대 15묶음까지 조회합니다. `stop_reason`이 `batch_limit`이고 같은 날 같은 자료를 쓰는 경우에만 직전 반환값을 `resume`으로 전달해 이어갑니다.
- 결과는 비교용입니다. 처음 수집한 자료를 고치거나 새 금액을 곧바로 반영하지 않습니다. 다시 수집한 근거와 최신 전체 목록을 함께 검증하고 마감 목록을 새로 받아 발행 조건을 확인합니다.

### 명부에서 사라진 법인을 확인할 때

직전 명부 또는 과거 상장 공시에만 있는 법인은 당일 기업개황을 확인합니다. 이전에 상장했다는 이유만으로 명부에 추가하거나 지금 종목코드가 없다는 이유로 제외하지 않습니다.

1. `--audit-only`의 `roster.recheck_codes`를 확인합니다. 금액 재검토나 목록 차이로 분류한 회사 전체를 전달하지 않습니다.
2. 승인된 수집 환경에서 `dartness.companies.exclusions.collect_exclusions(folder, codes, executed_at, fetch=fetch)`로 위 법인만 조회합니다. 반환된 `manifest_sha256`을 원본과 분리해서 보관합니다. 기업개황 응답에서 요청한 법인코드, 정상 응답, 기타법인(`E`) 구분을 모두 확인한 회사만 제외됩니다. 상장 구분이 남아 있으면 명부부터 다시 조사합니다.
3. 전체 목록과 기업개황을 모두 받은 뒤 당일 마감 목록을 새로 받습니다. 진단과 발행 명령에 `--exclusions`로 저장 폴더, `--exclusions-pin`으로 보관한 해시를 함께 전달합니다. 다른 날의 응답이나 마감 후 조회한 자료를 섞지 않습니다.
