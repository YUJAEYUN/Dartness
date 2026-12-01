---
pr: 131
issue: 126
date: 2026-12-01
stages: []
---

# 공시 읽기 에이전트의 도구 제한

## 한 줄 요약

Claude Code용 공시 읽기 에이전트에 읽기 도구만 허용하고 설정 확장을 CI에서 검사합니다. 현재 ChatGPT Work에는 이 설정이 적용되지 않으며 Claude Code에서 실제 제한되는지는 아직 확인하지 못했습니다.

## 지도에서의 위치

공시 해석 보조의 실행 환경 설정입니다. 현금 추출·금융 검증·엑셀 단계의 구현 상태는 바꾸지 않습니다.

## 무엇이 달라졌나

.claude/agents/dart-reader.md에 tools: Read를 설정했습니다. 파일 수정·셸 실행 도구를 허용하지 않으며 응답은 부모가 저장합니다. 기존 Python CI가 도구 추가·설정 필드 확장·중복을 검사합니다. 별도 API·의존성은 없습니다.

## 누가 무엇을 정했나

사용자는 실제 쓰기 제한 개선을 승인했습니다. 에이전트는 현재 Work에 개별 권한 인자가 없고 Codex CLI도 초기화에서 실패하는 것을 확인해 강제 격리 성공으로 세지 않았습니다. Claude Code의 공식 도구 허용 목록을 재사용하고 모델은 상속하도록 정했습니다. 독립 리뷰의 지적에 따라 프로젝트 지침 자동 로드는 별도 초기 문맥임을 명시했습니다.

## 확인해 주세요

새 제품 기준에 대한 결정은 없습니다. Claude Code 실행 환경에서 프로필 로드와 실제 도구 제한 검사가 남았습니다. 현재 Cloud에는 Claude Code 실행 파일이 없어 이 검사를 수행할 수 없습니다.

## 확인한 것과 못 한 것

프로필 검사와 독립 리뷰를 수행했습니다. 현재 Work는 강제 읽기 전용이 아니며, 별도 Codex CLI의 두 시도는 모델 실행 전 실패했습니다. 파일 미생성만으로 쓰기 차단을 입증하지 않습니다. Claude Code 실제 제한·두 세션 연결·packet 경로 격리는 미검증이며 handoff의 권한 미인증 표시를 유지합니다. 전체 검사·병합·배포 근거는 PR에 기록합니다.

## 근거

- [읽기 전용 프로필과 실제 검사 절차](../guides/native-subagents.md#claude-reader)
- [플랫폼별 조사 기록](https://github.com/YUJAEYUN/Dartness/blob/main/docs/evidence/native-reader-permissions-20261201.json)
- [이슈 #126](https://github.com/YUJAEYUN/Dartness/issues/126)
- [PR #131](https://github.com/YUJAEYUN/Dartness/pull/131)
