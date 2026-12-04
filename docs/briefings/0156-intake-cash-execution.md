---
pr: 156
issue: 155
date: 2026-12-04
stages: [A]
---

# 확정 조건을 현금 수집·엑셀에 연결

## 한 줄 요약

사용자가 답한 조회 조건을 다시 입력하지 않고 기존 수집·검증·통합 엑셀에 전달합니다.

## 지도에서의 위치

```mermaid
flowchart LR
    A[확정 입력과 운영 설정 검사] --> B[기존 수집·최신 선택]
    B --> C[기존 금액·원문 검증]
    C --> D[통합 JSON·엑셀]
    classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
    class A changed
```

## 무엇이 달라졌나

query-intake-v1을 다시 검사해 기존 수집 계획으로 연결합니다. 운영 설정이 금액·시점·범위·검토 옵션을 덮어쓰거나 특정 법인으로 축소하지 못하게 합니다. 기존 workflow 입력을 재사용하고 날짜 변경·예산·보류·미처리를 유지합니다. 검토 내역 선택은 기존 별도 시트로 전달됩니다.

## 누가 무엇을 정했나

사용자가 남은 기능의 구현을 요청했습니다. 기존 조건·호출 상한·금융 정답·권한·의존성·CI 강도는 유지했습니다. workflow_dispatch의 입력10개 한도 때문에 새 입력 대신 기존 JSON에 intake/execution 두 구역을 사용했습니다.

## 확인해 주세요

추가 제품 결정 요청은 없습니다. 실제 신규 대량 호출은 수행하지 않으며, 한도 내 실행을 전수 완료로 표시하지 않습니다.

## 확인한 것과 못 한 것

합성 공식 응답으로 확정 조건→기존 수집→최신/지정일→JSON·엑셀을 검사합니다. 잘못된 입력은 호출 전에 차단하고 기간/범위·검토 시트·예산/날짜 오류·미처리를 보존합니다. 실제 새 DART 조회·전수 재개·새 공시 정확도·다른 유형은 미완료입니다. 최종 독립 검토·CI·배포 근거는 PR에 기록합니다.

## 근거

- [실행 연결 계약](../specs/intake-cash-execution.md)
- [런타임 실행 안내](../guides/intake-cash-execution.md)
- [기존 수집 계약](../specs/universe-cash-run.md)
- [이슈 #155](https://github.com/YUJAEYUN/Dartness/issues/155)
- [PR #156](https://github.com/YUJAEYUN/Dartness/pull/156)
