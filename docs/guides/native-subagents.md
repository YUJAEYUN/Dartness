# 기존 서브에이전트로 공시를 읽는 방법

상태: 2026-12-01 사용자 승인. 별도 모델 API를 연결하지 않습니다. 부모 에이전트가 Codex·Claude Code의 기존 위임 도구를 사용하며, Python은 고정 입력 전달과 응답 검사만 수행합니다. Codex에서 개발용 실제 한 쌍의 연결을 확인했고 Claude Code의 실제 실행은 아직 확인하지 않았습니다.

## 처리 순서

1. 기존 수집·식별자 검사로 원문을 고정하고 InterpretationTask를 만듭니다. 현금은 cash_interpretation_task를 재사용합니다. 정답·파서의 결과를 작업 입력에 넣지 않습니다.
2. task.to_dict()를 task.json으로 저장하고 아래 prepare 명령으로 별도 역할 파일을 만듭니다. 기존 디렉터리는 덮어쓰지 않습니다.
3. 부모가 새 서브에이전트 둘을 시작합니다. Codex에서는 fork_turns=none으로 전체 대화를 넘기지 않고 역할별 파일만 전달합니다. 검토자에게 제안자의 답을 전달하지 않습니다. Claude Code에서도 새 문맥과 전달 범위를 해당 플랫폼에서 확인해야 합니다.
4. 파일 읽기는 입력 전달 과정이며 이후 원문을 해석해 계약 JSON만 반환하게 합니다. 파일 수정·네트워크 수집·금액 계산을 맡기지 않습니다. 현재 도구에서 읽기 전용 권한을 강제할 수 없으면 지시 수준이라고 기록합니다.
5. 부모가 응답을 각각 저장하고 플랫폼이 반환한 실제 세션 식별자를 별도로 기록합니다. 모델이 자칭한 식별자나 부모가 지어낸 이름으로 독립성을 표시하지 않습니다. 현재 Codex 도구는 /root/하위작업 형태의 실제 식별자를 반환하므로 해당 형식도 허용합니다.
6. 아래 review 명령으로 작업 해시·인용·구간·세션·합의를 검사합니다. 합의가 있어도 유형별 코드 검사를 통과해야 금액과 조건을 확정할 수 있습니다.

```bash
python -m dartness.subagent_handoff prepare --task task.json --output packet
python -m dartness.subagent_handoff review \
  --task packet/task.json \
  --proposer-response proposer-response.json --proposer-session /root/actual_proposer_session \
  --reviewer-response reviewer-response.json --reviewer-session /root/actual_reviewer_session \
  --host codex --output audit.json
```

예시의 세션 인자는 실제 플랫폼 식별자로 바꿔야 합니다. 식별자 문법은 영문·숫자·밑줄·하이픈의 기존 ID 또는 해당 문자로 된 슬래시 경로입니다. Claude Code는 --host claude-code를 사용합니다. 실제 세션 식별자를 확인할 수 없으면 진행하지 않습니다.

review 종료 코드 0은 원문 구간 합의, 1은 확인 필요, 2는 입력/출력 오류입니다. 금융 검증 성공을 뜻하지 않습니다. 출력 파일은 덮어쓰지 않습니다. 비밀값이나 원문 전체를 오류 메시지에 출력하지 않습니다.

## 권한과 실행 근거

Python은 모델 API·CLI·셸·서브에이전트를 호출하지 않습니다. 부모가 현재 플랫폼의 위임 도구를 사용하는 방식입니다. 세션 식별자는 부모가 기록하는 신뢰 입력이며 파일만으로 실제 실행이나 출처를 인증하지 않습니다. 감사 출력은 tool_permission_isolation=not_attested와 financial_validation=not_performed_by_handoff를 포함합니다.

같은 모델이 같은 잘못된 해석에 동의할 수 있습니다. 새 문맥·서로 다른 세션·일치하는 구간만으로 정확성을 보장하지 않습니다. [실제 연결 기록](../evaluations/native-subagents-2026.md)은 개발용 사례이고 권한 격리나 새 법인의 정확도 평가가 아닙니다.
