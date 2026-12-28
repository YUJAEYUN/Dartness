---
pr: 280
issue: 269
date: 2026-12-28
stages: [C]
---

# 현금흐름표 기말 잔액을 XBRL과 대조하는 방법

## 한 줄 요약

현금흐름표의 기말 금액에 표준 현금 계정 코드를 쓴 회사도 원문 칸과 같은 XBRL 항목을 찾을 수 있습니다.

## 지도에서의 위치

```mermaid
flowchart TD
    B[법인 자체 재무상태표에 현금및현금성자산이 없음] --> C[현금흐름표 기말 칸과 XBRL 대조]
    C -->|일치| D[원 단위로 조회 조건과 비교]
    C -->|누락 또는 충돌| H[판정 보류]
    classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
    class C changed
```

## 무엇이 달라졌나

대신증권의 재무상태표에는 현금및예치금이 있습니다. 이 항목은 조회에 쓰지 않습니다. 현금흐름표에는 2026년 9월 30일 기말 현금및현금성자산이 1,663,409,515천 원으로 따로 나옵니다. 이전에는 XBRL에 기말 전용 코드가 없어 멈췄습니다. 이제 원문 기말 칸과 같은 표준 계정으로 표시한 1,663,409,515,000원도 대조합니다.

## 누가 무엇을 정했나

[기존 결정](https://github.com/YUJAEYUN/Dartness/issues/57)에 따라 재무상태표에 해당 계정이 없을 때만 같은 공시의 현금흐름표 기말 잔액을 사용합니다. 에이전트는 표준 계정으로 대조할 때 원문 칸의 계정 코드, 기간과 재무 범위를 가리키는 식별자, 금액의 표시 정밀도가 XBRL과 모두 일치해야 한다는 검사 방법을 택했습니다.

## 확인해 주세요

새로 결정할 사항은 없습니다. 같은 법인의 같은 기간과 금액을 확인하는 기준을 유지합니다.

## 확인한 것과 못 한 것

대신증권 사례를 바탕으로 만든 테스트는 수정 전 1개가 실패했고 수정 후 13개 모두 통과했습니다. 아래 세 회사의 원문과 XBRL을 따로 다시 읽어 대조했습니다. 조사 중인 전수 결과는 그대로 두었습니다. 이 재검사만으로 최신 명단을 발행할 수 없습니다.

## 근거

- [원문 계정이 없는 경우](../specs/cash-table-extraction.md#closing-cash-flow) · [XBRL 대조](../specs/universe-cash-run.md#xbrl-recheck)
- [세 회사의 기말 금액과 공시 원문 위치](../evaluations/cash-xbrl-2026.md#closing-cell)
- [수집 실행](https://github.com/YUJAEYUN/Dartness/actions/runs/52200343539) · [테스트와 수정 내용](https://github.com/YUJAEYUN/Dartness/pull/280/files)
