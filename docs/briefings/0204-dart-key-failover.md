---
pr: 204
issue: 203
date: 2026-12-09
stages: [B]
---

# DART 호출 한도 초과 시 예비 키로 이어서 조회

## 한 줄 요약

DART가 호출 한도 초과를 답하면 등록한 다음 키로 같은 공시 요청을 이어갑니다.

## 지도에서의 위치

```mermaid
flowchart LR
  B[OpenDART 요청] --> C{공식 한도 초과 응답}
  C -->|다음 키 있음| D[호출 예산과 시간 확인]
  D -->|요청 가능| B
  D -->|예산이나 시간 소진| G[실행 기준에 따라 저장하고 종료]
  C -->|모든 키 소진| E[한도 초과로 종료]
  C -->|다른 응답| F[기존 응답 검사]
  classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
  class B changed
```

## 무엇이 달라졌나

후보 탐색과 현금 전수 조회가 공통 키 전환 코드를 사용합니다. 각 실행은 기존 요청 예산과 기록을 관리합니다. 실패한 시도와 다음 키로 보낸 시도를 각각 셉니다.

## 누가 무엇을 정했나

사용자는 등록한 예비 키로 조회를 이어가고 키 관리가 공시 판정에 얽히지 않도록 요청했습니다. 전환은 OpenDART의 `020` 응답에 적용합니다. 모든 예비 키가 소진되면 해당 실행을 중단합니다.

## 확인해 주세요

GitHub Actions에서는 기존 저장소 시크릿 `DART_API_KEY`, `DART_API_KEY_2`, `DART_API_KEY_3`를 사용합니다. 새 조회의 호출 설정은 [공통 DART 조회 계약](../specs/filing-tools.md#api-key-failover)에서 확인합니다.

## 확인한 것과 못 한 것

합성 응답으로 같은 요청의 전환, 동시 요청, 예비 키 소진, 호출 예산과 시간 한도, 키가 포함된 응답의 저장 차단을 확인합니다. 실제 키의 일일 할당량 소진 실험은 별도 범위입니다.

## 근거

- [전수 조회 키 전환 계약](../specs/universe-cash-run.md#api-key-failover)
- [작업 이슈 #203](https://github.com/YUJAEYUN/Dartness/issues/203)
- [PR #204](https://github.com/YUJAEYUN/Dartness/pull/204)
