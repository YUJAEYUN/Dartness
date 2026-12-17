---
pr: 124
issue: 121
date: 2026-11-30
stages: [A]
---

# 명부 수집에 동시 처리 선택과 안전장치 연결

## 한 줄 요약

기업개황을 동시에 확인할 수 있게 연결하고 호출 예산·날짜·실패 처리·진행 기록을 보호합니다.

## 지도에서의 위치

```mermaid
flowchart LR
    A[현재 상장 명부 확인] --> B[공시 원문 수집]
    B --> F[현금 조건 조회]
    F --> I[엑셀 출력]
    classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
    class A changed
```

## 무엇이 달라졌나

공통 명부/공시 연결·현금 실행기에 profile_workers=1/2/4를 연결합니다. 기본 1은 기존 순차 처리입니다. 동시 2/4개는 시작 간격 0.5/0.25초, 대기 작업도 동시 수 이내입니다. 공유 요청 예산과 진행 기록을 보호하고 오류 뒤 새 요청을 중단한 다음 진행 중 요청 종료를 기다립니다. 정상 응답 완료 순서가 달라도 결과는 법인코드 순서를 유지합니다.

## 누가 무엇을 정했나

사용자는 동시 처리 연결과 속도 상한의 제한 실험을 진행하기로 했습니다. 공개 20개 법인에 최대 80회·동시 4개·시작 간격 0.25초로 비교하며 기본 순차와 기존 두 개 비교 모드는 유지합니다. 대상·당일 관측·세 시장 완전성·예산 총량·금액/출력 기준·기존 정답·권한·의존성은 유지합니다.

## 확인해 주세요

현재 추가 제품 판단은 없습니다. 실제 수천 회 호출과 전수 금액 검증은 시작하지 않습니다. 작은 표본의 속도를 전수 시간/오류율로 환산하지 않습니다.

## 확인한 것과 못 한 것

합성 응답으로 결과 순서·동시 수/간격·예산 부족·날짜 변경·개별 실패·오류 뒤 중단과 진행 중 요청 종료·공유 기록을 검사합니다. 실제 80회가 모두 성공했고 순차 평균 12.921초·동시 4개 5.329초였습니다. 최대 동시 4개·최소 시작 간격 0.250초·반복 해시 일치를 확인했고 오류는 없었습니다. 실제 전수 명부를 이 실행에서 수집한 것은 아닙니다. 금융업/외화/모든 정정·전수 결과·독립 명부 평가는 여전히 후속입니다.

## 근거

- [속도 실험](../design/universe-speed-options.md), [공통 명부 계약](../specs/listed-universe.md), [현금 실행 연결](../specs/universe-cash-run.md)
- [PR #124](https://github.com/YUJAEYUN/Dartness/pull/124), [이슈 #121](https://github.com/YUJAEYUN/Dartness/issues/121)
- src/dartness/companies/profile_pool.py, src/dartness/companies/universe.py, tests/companies/test_profile_pool.py, tests/cash/workflows/test_universe_parallel_runner.py
