---
pr: 208
issue: 198
date: 2026-12-09
stages: [C, D]
---

# 법인 자체 재무상태표의 다른 서식에서 현금 확인

## 한 줄 요약

사업보고서의 공식 재무제표 절에서 법인 자체 재무상태표와 당기 현금 칸을 확인해 판정합니다.

## 지도에서의 위치

```mermaid
flowchart LR
  C[공식 재무제표 절에서 원문 표 확인] --> D[날짜와 기수가 맞는 현금 칸 확인]
  D -->|확인| H[원화 금액과 조건 비교]
  D -->|기수 충돌·금액 칸 모호| R[근거와 함께 확인 필요]
  classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
  class C,D changed
```

## 무엇이 달라졌나

공식 목차와 표 제목으로 범위를 확인합니다. 합쳐진 머리글 아래 숫자가 하나면 원문의 해당 칸을 확인하고, 기수와 날짜가 다르거나 금액 칸이 모호하면 보류합니다.

## 누가 무엇을 정했나

사용자는 #198을 테스트 주도 개발의 첫 적용으로 진행하도록 승인했습니다. 별도 세션에서 공시와 반례를 확인하고 테스트를 구현 전에 커밋했습니다. [선행 테스트 커밋](https://github.com/YUJAEYUN/Dartness/commit/eff2556e2ff8e0a7bb243d586b726ab30274e201)

## 확인해 주세요

세 곳의 법인 자체 현금을 확인했습니다. 질경이는 1,633,959,518원, 프로젠은 515,417,398원, 제노텍은 708,761,334원입니다. 500억 원 조건을 모두 미충족하고, 판도라티비는 날짜와 기수가 충돌해 금액을 확정하지 않습니다.

## 확인한 것과 못 한 것

저장한 공시로 기존 실패를 재현한 다음 같은 테스트로 공시와 정확한 셀 위치를 확인했습니다. 이 작업의 검증 대상은 지정 공시와 저장한 최신 공시 이력입니다. 모든 재무제표 서식과 새 전수 조회는 별도 검증이 필요합니다.

## 근거

- [법인 자체 사업보고서 서식](../specs/cash-table-extraction.md#standalone-annual-format)
- [테스트 작성과 검토](../guides/testing.md)
- [작업 이슈 #198](https://github.com/YUJAEYUN/Dartness/issues/198)
- [전수 결과 검증 #121](https://github.com/YUJAEYUN/Dartness/issues/121)
- [다른 표 구조 검증 #172](https://github.com/YUJAEYUN/Dartness/issues/172)
- [PR #208](https://github.com/YUJAEYUN/Dartness/pull/208)
