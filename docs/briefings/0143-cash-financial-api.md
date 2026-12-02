---
pr: 143
issue: 142
date: 2026-12-02
stages: [D]
---

# 공식 재무 API의 현금 조회

## 한 줄 요약

공식 API의 현금 행을 검사하고 동일 원문에 연결해 조건 비교·엑셀로 출력합니다.

## 지도에서의 위치

```mermaid
flowchart LR
    A[지정 공시·조건] --> D[공식 API 현금 검사]
    D --> B[원문 기간·범위·가능한 금액 대조]
    B --> C[기존 조건 비교·엑셀]
    D -->|정보 부족| E[기존 원문 추출]
    classDef changed fill:#dbeafe,stroke:#2563eb,stroke-width:3px
    class D changed
```

## 무엇이 달라졌나

fnlttSinglAcntAll.json을 기존 공식 통신 함수로 한 번 호출하고 당기·BS·표준 현금 계정·KRW·법인/접수번호를 검사합니다. API에 없는 실제 날짜와 범위는 같은 원문에 연결합니다. 자료 없음/모호함/금액 충돌은 사유를 보존해 원문으로, 인증/호출제한/통신 오류는 중단합니다. 기존 명령에 실제 API·저장 JSON 재생 옵션을 추가했습니다.

## 누가 무엇을 정했나

사용자가 공식 재무 API 현금 조회 구현을 선택했습니다. 에이전트는 공식 규격을 확인하고 기존 Fetch·원문 검사·정확한 원화·조건 비교·엑셀을 재사용했습니다. 기존 금융 정답·의존성·전수 예산·권한·검사 강도는 변경하지 않습니다.

## 확인해 주세요

이 지정 공시 API 기능에 추가 제품 결정은 없습니다. 일괄 실행기의 자동 API 분기·최신 유효본 선택·전수 조회 완료는 별도입니다.

## 확인한 것과 못 한 것

보관 실제 API/원문과 기존 대한약품 정답을 재사용합니다. 실패·다른 계정/기간/통화/접수번호·중복·금액 충돌·원문 fallback·오프라인·엑셀 링크를 검사합니다. 독립 리뷰가 발견한 금액 충돌 처리, JSON과 엑셀의 링크 상태, 재생과 실제 호출 수 의미를 수정하고 회귀 검사로 연결했습니다. 분기 연결은 합성 사례이며 새 실제 정확도 평가로 세지 않습니다. 새 DART/모델 호출·새 법인 평가·전체 격리는 수행하지 않았습니다. 최종 CI·리뷰·병합·배포 근거는 PR에 기록합니다.

후속 [PR #144 브리핑](../briefings/0144-api-conflict-review.md)에서 금액 충돌 시 원문으로 대체하던 부분을 기존 요구사항의 확인 필요 처리로 바로잡았습니다. 이 문단 위의 충돌 fallback 설명은 PR #143 당시 구현 기록입니다.

## 근거

- [실제 저장 응답 CLI 재생 근거](https://github.com/YUJAEYUN/Dartness/blob/main/docs/evidence/cash-financial-api-20261202.json)
- [API 현금 실행 계약](../specs/cash-financial-api.md)
- [이슈 #142](https://github.com/YUJAEYUN/Dartness/issues/142)
- [PR #143](https://github.com/YUJAEYUN/Dartness/pull/143)
