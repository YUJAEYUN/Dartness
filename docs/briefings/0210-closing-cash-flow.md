---
pr: 210
issue: 57
date: 2026-12-09
stages: [C, D, E]
---

# 같은 공시의 현금흐름표 기말 현금 확인

## 한 줄 요약

재무상태표에 계정이 없음을 확인하면 같은 공시의 현금흐름표에서 기말 현금및현금성자산을 확인합니다.

## 지도에서의 위치

```mermaid
flowchart LR
  C[재무상태표의 계정 확인] -->|계정 없음 확인| D[현금흐름표 당기말 금액 검증]
  D -->|값 확인| E[조회 기준과 원문 금액 위치 표시]
  D -->|근거 부족| R[확인 필요]
  classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
  class C,D,E changed
```

## 무엇이 달라졌나

DART의 동일 접수 건에서 법인 범위·기준일·원문 숫자·단위가 맞는지 확인합니다. 현금흐름표를 사용한 경우 엑셀과 화면 조회 기준에서 출처를 볼 수 있습니다.

## 누가 무엇을 정했나

사용자는 영업 대상 법인을 찾는 목적에 맞춰 근거 기준을 정하도록 맡겼습니다. 별도 세션에서 대신증권의 공식 원문과 반례를 확인하고 기대 결과를 먼저 고정했습니다. [선행 테스트](https://github.com/YUJAEYUN/Dartness/commit/b36410c)

## 확인해 주세요

대신증권 2026년 9월 30일 법인 자체 현금및현금성자산 1,663,409,515,000원은 500억 원 조건을 충족합니다. 조회 기준에는 `현금흐름표 기말`이 표시됩니다. [원문 확인 #57](https://github.com/YUJAEYUN/Dartness/issues/57)

## 확인한 것과 못 한 것

대신증권의 공식 화면과 원문 숫자를 대조하고 엑셀 링크를 확인했습니다. 현금 행을 읽지 못했던 저장 공시 28곳을 같은 조건으로 다시 검증해 충족 21곳, 미충족 3곳, 확인 필요 4곳을 기록했습니다. 판정한 24곳의 기준일·금액·접수번호를 원문에서 별도로 읽은 결과와 대조했습니다. 최초 전수 조회의 결과 파일은 보존했습니다.

## 근거

- [조회 범위와 금액 기준](../specs/requirements.md#cash-scope)
- [현금흐름표 기말 추출 계약](../specs/cash-table-extraction.md#closing-cash-flow)
- [작업 이슈 #57](https://github.com/YUJAEYUN/Dartness/issues/57)
- [PR #210](https://github.com/YUJAEYUN/Dartness/pull/210)
