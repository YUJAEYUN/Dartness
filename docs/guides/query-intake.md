# 런타임에서 조회 조건 확인하기

이 문서의 명령은 에이전트가 현재 조건 확인 도구를 호출하는 방법입니다. 사용자에게 명령 입력을 요구하는 제품 흐름이 아닙니다. 지원 범위를 벗어난 요청은 [업무 수행 기준](../specs/agent-work-contract.md)에 따라 조건·도구 한계를 먼저 확인합니다.

대상: Codex·Claude Code. 별도 모델 API나 웹 채팅 없이 현재 세션이 자연어를 해석하고 아래 Python 명령으로 조건·질문을 검사합니다. [입력 계약](../specs/query-intake.md)과 기존 [공통 정책](../specs/common-query-contract.md)이 기준입니다.

## 1. 요청을 구조화합니다

현재 세션은 사용자가 말한 조건만 추출합니다. 문장에 없는 최신/6개월/금액을 채우지 않습니다. 금액 인용은 숫자와 단위를 포함한 금액 표현만 사용합니다. 코드가 기존 금액 변환기로 원/천원/백만원/억원을 대조합니다. `억`처럼 원이 생략된 표현도 이 원화 현금 요청의 표현 범위로 처리하며 달러·외화·복합 단위는 unresolved로 남깁니다. 사용자에게 보일 요약에서는 통화를 반드시 표시합니다.

다음은 **합성 요청 예시**이며 실제 사용자 답변·실제 공시 실행이 아닙니다.

```json
{
  "contract_version": "query-intake-v1",
  "request": "현금및현금성자산 500억원 이상인 기업 찾아줘",
  "extracted": {
    "query_type": {"value": "cash", "quote": "현금및현금성자산"},
    "operator": {"value": "gte", "quote": "이상"},
    "minimum_krw": {"value": "50000000000", "quote": "500억원"}
  },
  "answers": {},
  "unresolved": []
}
```

원문에서 부정·복합 조건·기간·통화·특정 법인을 놓치지 않았는지 확인합니다. 이번 연결은 현재 상장법인 전체의 현금 `이상` 조건을 지원합니다. 추출한 현금 유형에 `현금` 또는 `현금및현금성자산`이라는 계정 전체를 인용합니다. `현금이 아닌 자산` 같은 충돌은 확인 질문으로 풀고, 사용자가 조회 계정을 정하면 그 요청을 다시 검사합니다. 해석이 남은 다른 조건은 `unresolved`에 기록합니다.

## 2. 질문을 받습니다

```bash
PYTHONPATH=src python -m dartness.query_intake_cli \
  --input /tmp/request.json \
  --executed-at 2026-12-04T09:00:00+09:00 \
  --output /tmp/question.json
```

실제 사용 시 실행 시각을 시간대와 함께 전달합니다. 코드가 한국 실행 날짜를 계산합니다. 반환 JSON의 question에는 field·title·description·choices·input_kind·sha256이 있습니다. 위 예시는 mode를 먼저 묻고 선택 후 max_age_months를 묻습니다. `needs_input`·`blocked`는 종료 코드 2, `conditions_complete`는 0, 파일/입력 오류는 1입니다. 0은 조회 실행 성공이 아닙니다.

## 3. 현재 런타임의 질문 도구로 보여줍니다

- Codex에서는 사용할 수 있는 `request_user_input_async` 등 질문 도구의 선택지로 choices의 label을 표시합니다. 실제 응답을 받은 뒤 대응하는 value를 전달합니다. 첫 버튼이 화면상 미리 선택돼 있어도 응답을 받기 전에는 적용하지 않습니다.
- Claude Code에서는 실행 환경이 제공하는 선택형 질문 도구를 사용합니다. 실제 Claude 버튼 표시/클릭은 이번 변경에서 실행 검증하지 않았습니다.
- 선택 개수 제한이 있다면 선택지의 일부를 조용히 버리지 말고 나누어 제시합니다. 직접 입력은 input_kind에 따라 받아 코드로 검사합니다. 도구가 없으면 같은 질문을 텍스트로 제시하며 버튼이 있다고 주장하지 않습니다.
- 시점과 개월 수에 추천 기본값을 붙이지 않습니다. max_age_months는 정확히 일치/3/6/12개월 버튼과 직접 입력입니다. 임의로 6개월을 선택하지 않습니다.
- DART에 공시가 있는지, 단위가 무엇인지는 사용자에게 묻는 요청 조건이 아닙니다. 도구와 원문으로 확인합니다.

## 4. 실제 답변을 적용합니다

이전 결과의 draft를 별도 state.json으로 저장하고 질문의 sha256/field를 그대로 전달합니다. 아래 6개월은 합성 예시입니다.

```bash
PYTHONPATH=src python -m dartness.query_intake_cli \
  --input /tmp/state.json \
  --executed-at 2026-12-04T09:00:00+09:00 \
  --question-sha256 QUESTION_SHA256 \
  --field max_age_months --value 6 \
  --output /tmp/next.json
```

문자열 값은 JSON 문자열로 전달합니다. 예를 들어 `--value '"latest"'`입니다. `--value`를 셸 코드로 만들지 않습니다. 필드·질문 해시가 바뀌었거나 한국 날짜가 넘어갔다면 질문을 새로 생성합니다. 기존 파일은 덮어쓰지 않습니다. 파일은 사용자의 자연어를 담으므로 공개 저장소에 커밋하지 않습니다.

## 5. 조건 요약을 보여줍니다

`conditions_complete`의 summary는 request_extraction(요청에서 해석), user_selection(사용자 응답), approved_default(기존 합의)를 구분합니다. 사람이 볼 때는 다음처럼 한국어로 바꿔 요약합니다.

> 현금및현금성자산 500억 원 이상 · 법인별 최신 자료 · 이전 6개월까지 허용 · 법인 자체 · 실행일 현재 코스피/코스닥/코넥스 상장법인 · 검토 내역 제외
>
> 기본 적용: 법인 자체, 현재 상장법인 전체, 검토 내역 제외.

Python의 `evaluate_intake(...).conditions`에서 기존 QueryRun, scope, minimum_krw를 얻습니다. 이를 실제 실행기에 연결하기 전 수집 범위·예산·저장 원천·추가 기능 지원을 확인합니다. 특히 전체 상장법인 조건을 소수 시험 법인 실행으로 조용히 바꾸거나, include_review=true를 지원하지 않는 실행기에 전달하고 무시하면 안 됩니다. 이번 CLI는 네트워크·모델·공시 조회·엑셀 생성을 수행하지 않습니다.

확정 조건에서 기존 수집·엑셀까지의 연결은 [실행 안내](intake-cash-execution.md)에서 찾습니다. 호출 예산과 수집 시작일을 별도로 검증하며 기존 한도와 미처리를 유지합니다.
