# 기존 서브에이전트로 공시를 읽는 방법

상태: 2026-12-01 사용자 승인. 별도 모델 API를 연결하지 않습니다. 부모 에이전트가 Codex·Claude Code의 기존 위임 도구를 사용하며, Python은 고정 입력 전달과 응답 검사만 수행합니다. Codex 개발용 한 쌍과 [새 원문 확대 평가](../evaluations/native-source-evaluation-2026.md)를 확인했고 Claude Code의 실제 실행은 아직 확인하지 않았습니다.

## 최신 현금 조회에서 검토를 요청할 때

부모는 저장소의 `.agents/skills/dartness-cash/SKILL.md`에서 [공시 선택](../specs/cash-financial-api.md#automatic-routing)과 [조회 중 검토 요청](../specs/cash-cell-review.md#native-parent) 순서를 찾을 수 있습니다. `--native-review`는 해당 역할의 임시 폴더에 그 역할의 인덱스와 원문 조각·칸 목록 또는 두 표를 비교할 질문 하나만 만듭니다. 답을 받기 전후에 파일을 대조합니다. 처음부터 두 역할의 파일을 함께 준비하는 아래 수동 절차와 구분하세요.

공유 작업 폴더를 읽을 수 있는 세션이라면 임시 폴더를 나눠도 다른 경로에 접근할 수 있습니다. [실제 권한](#reader-permissions)을 확인하기 전에는 공개 저장 자료로만 시험합니다.

## 처리 순서

1. 기존 수집·식별자 검사로 원문을 고정하고 InterpretationTask를 만듭니다. 현금은 cash_interpretation_task를 재사용합니다. 정답·파서의 결과를 작업 입력에 넣지 않습니다.
2. task.to_dict()를 task.json으로 저장하고 아래 prepare 명령으로 별도 역할 파일을 만듭니다. 기존 디렉터리는 덮어쓰지 않습니다. prepare가 출력한 작업 해시는 모델 호출 전에 부모가 따로 보관합니다.
3. 부모가 새 서브에이전트 둘을 시작하고 proposer-index.json/reviewer-index.json과 인덱스가 지정한 원문 조각만 각각 전달합니다. 원문을 담은 기존 proposer.json/reviewer.json은 호환용이며 긴 파일을 도구로 한 번에 출력하지 않습니다. Codex에서는 fork_turns=none으로 전체 대화를 넘기지 않고 역할별 파일만 전달합니다. 검토자에게 제안자의 답을 전달하지 않습니다. Claude Code에서도 새 문맥과 전달 범위를 해당 플랫폼에서 확인해야 합니다.
4. 원문 조각은 최대 4,096자이며 한 도구 출력에는 최대 두 조각만 포함합니다. 입력 전달 단계에 지정된 조각을 모두 읽고 출력이 잘리거나 부족하면 보류합니다. 이후 원문을 해석해 계약 JSON만 반환하게 합니다. 파일 수정·네트워크 수집·금액 계산을 맡기지 않습니다. 현재 도구에서 읽기 전용 권한을 강제할 수 없으면 지시 수준이라고 기록합니다.
5. 부모가 응답을 각각 저장하고 플랫폼이 반환한 실제 세션 식별자를 별도로 기록합니다. 모델이 자칭한 식별자나 부모가 지어낸 이름으로 독립성을 표시하지 않습니다. 현재 Codex 도구는 /root/하위작업 형태의 실제 식별자를 반환하므로 해당 형식도 허용합니다.
6. 아래 review 명령으로 작업 해시·인용·구간·세션·합의를 검사합니다. 합의가 있어도 유형별 코드 검사를 통과해야 금액과 조건을 확정할 수 있습니다.

```bash
DARTNESS_TASK_SHA256="$(python -m dartness.subagent_handoff prepare --task task.json --output packet)"
python -m dartness.subagent_handoff review \
  --packet packet --expected-task-sha256 "$DARTNESS_TASK_SHA256" \
  --proposer-response proposer-response.json --proposer-session /root/actual_proposer_session \
  --reviewer-response reviewer-response.json --reviewer-session /root/actual_reviewer_session \
  --host codex --output audit.json
```

예시의 세션 인자는 실제 플랫폼 식별자로 바꿔야 합니다. 식별자 문법은 영문·숫자·밑줄·하이픈의 기존 ID 또는 해당 문자로 된 슬래시 경로입니다. Claude Code는 --host claude-code를 사용합니다. 실제 세션 식별자를 확인할 수 없으면 진행하지 않습니다.

review의 --packet은 부모가 따로 보관한 작업 해시를 필수로 받고, 역할 인덱스와 각 조각의 범위/내용·전체 재조립 원문을 확인합니다. 누락·잘림·순서/경계 이동·변조·심볼릭 링크는 거절합니다. 원문 전체를 유지하면서 조각 경계만 옮기는 반례도 검사합니다. 모델이 실제로 모두 읽었는지는 이 파일 검사로 인증하지 않습니다. 기존 --task 경로는 호환용이며 감사의 input_delivery에서 task_file_only로 구분합니다.

review 종료 코드 0은 원문 구간 합의, 1은 확인 필요, 2는 입력/출력 오류입니다. 금융 검증 성공을 뜻하지 않습니다. 출력 파일은 덮어쓰지 않습니다. 비밀값이나 원문 전체를 오류 메시지에 출력하지 않습니다.

## 권한과 실행 근거

Python은 모델 API·CLI·셸·서브에이전트를 호출하지 않습니다. 부모가 현재 플랫폼의 위임 도구를 사용하는 방식입니다. 세션 식별자는 부모가 기록하는 신뢰 입력이며 파일만으로 실제 실행이나 출처를 인증하지 않습니다. 감사 출력은 tool_permission_isolation=not_attested와 financial_validation=not_performed_by_handoff를 포함합니다.

같은 모델이 같은 잘못된 해석에 동의할 수 있습니다. 새 문맥·서로 다른 세션·일치하는 구간만으로 정확성을 보장하지 않습니다. [실제 연결 기록](../evaluations/native-subagents-2026.md)은 개발용 사례이고 권한 격리나 새 법인의 정확도 평가가 아닙니다.

## 현재 환경의 권한 검사 결과

권한 제한을 추가할 수 있는 범위와 실행 장애는 [후속 검사](../evidence/native-reader-permissions-20261201.json)에 기록했습니다. 현재 ChatGPT Work 도구는 하위 에이전트별 권한 인자가 없고 부모의 도구를 물려받습니다. 커스텀 Codex 에이전트 파일에 sandbox_mode만 적어도 부모 권한을 덮어쓰지 않습니다. 별도 Codex CLI 읽기 전용 세션은 두 번 모두 app-server 초기화에서 실패해 모델이 시작되지 않았습니다. canary가 그대로인 것은 쓰기 차단 성공이 아닙니다. 전역 설정·인증·권한은 바꾸지 않았습니다.

<a id="reader-permissions"></a>

### 현재 Codex 환경의 적용 범위

현재 ChatGPT Work의 하위 에이전트 호출 도구에는 개별 권한 프로필 인자가 없습니다. 커스텀 에이전트 파일의 sandbox_mode 설정도 부모 세션 권한을 덮어쓰지 않습니다. 따라서 “파일을 수정하지 말라”는 지시나 응답 검사만으로 강제 읽기 전용이 됐다고 표시하지 않습니다. handoff의 tool_permission_isolation=not_attested를 유지합니다.

별도 Codex CLI의 read-only 세션은 이 Cloud에서 app-server 초기화 오류로 시작되지 않았습니다. 로그·상태 저장 위치만 소유한 작업 경로로 바꾼 두 번째 시도도 같은 오류였습니다. 전역 설정·인증·권한을 바꾸거나 추가 API를 연결하지 않았습니다. 수정되지 않은 시험 파일은 도구 실행 전 실패의 결과이며 쓰기 차단 증거가 아닙니다.

Claude Code에는 실제 도구 허용 목록 설정이 있지만, 사용자가 현재 사용하지 않는다고 확인했습니다. 따라서 Claude 전용 프로필·검사·의존성은 추가하지 않습니다. 다른 호스트의 설정이 현재 Codex에 적용되는 것처럼 설명하지 않습니다.

이 환경에서 추가로 확인 가능한 사항과 실제 권한 강제는 구분합니다. 원문 해시·응답 스키마·세션 분리·기존 금융 검증은 계속 사용하지만 파일 수정 권한 자체를 제거하지는 못합니다. 원문의 명령을 부모가 대신 실행하지 않고, 권한 격리 완료가 필요한 실행을 현재 도구로 검증 완료 처리하지 않습니다.

강제 제한을 완료하려면 하위 에이전트의 도구 권한을 제한할 수 있는 호스트나 실제로 시작되는 읽기 전용 Codex 세션이 필요합니다. 그 환경에서 읽기 성공, 쓰기 도구 미노출 또는 실제 쓰기 거절, 부모가 확인한 파일 미생성, 플랫폼 버전·실제 세션 ID를 함께 기록해야 합니다. 모델의 설명이나 파일 미생성만으로 통과 처리하지 않습니다. 실행 환경 변경이나 새 서비스 연결은 아직 정하지 않았으며 [이슈 #266](https://github.com/YUJAEYUN/Dartness/issues/266)에서 두 세션의 실제 권한 검증을 이어갑니다.

근거: [Codex 커스텀 에이전트 설정](https://developers.openai.com/codex/subagents/), [ChatGPT Work 서브에이전트](https://learn.chatgpt.com/docs/agent-configuration/subagents), [Claude Code 도구 허용 목록](https://code.claude.com/docs/en/sub-agents.md). 2026-12-01 확인했습니다.

[안전한 쓰기 검사](../evidence/native-write-probe-20261201.json)에서 네이티브 서브에이전트가 artifact 경로와 격리 작업 브랜치의 코드 폴더에 새 canary를 각각 만들 수 있었습니다. 코드 canary는 부모가 확인 후 삭제했고 기존 파일은 덮어쓰지 않았습니다. 따라서 현재 선택된 Cloud 환경을 강제 읽기 전용이라고 보고하지 않습니다. 다른 경로·비밀값·네트워크·Claude Code 환경의 권한은 검사하지 않았으며, 권한 격리 구현 완료가 아닙니다. 일반 handoff 감사의 not_attested와 이 환경에서의 실제 쓰기 반례를 구분합니다.

## 저장 응답을 지정 공시 실행에 재생

부모가 준비한 RecordedSubagents의 to_dict()를 새 JSON 파일로 저장한 뒤 기존 cash_report 명령에 --recorded-interpretation 파일경로를 추가합니다. [재생 계약](../specs/cash-report-slice.md)을 따르며 코드가 읽을 수 없는 경우에만 응답을 검토합니다. 실제 세션 ID를 부모가 기록해도 파일만으로 출처를 인증하지 못합니다. 이 경로는 모델·CLI·네트워크를 호출하지 않는 재생입니다. 저장 뷰어 HTML이 없으면 원 공시 링크로 남기며, 새로운 모델 정확도/권한 격리 평가가 아닙니다.
