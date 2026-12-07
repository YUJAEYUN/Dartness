# Dartness 대시보드

대시보드는 실행 경로와 시스템 지도를 보여줍니다. Codex·Claude Code에서 수행한 조사의 근거를 확인하거나, 현재 지원하는 범위를 살펴볼 때 엽니다. 개발 작업의 이슈·PR·CI 이력은 [GitHub 저장소](https://github.com/YUJAEYUN/Dartness)에서 확인합니다.

## 실행 경로

[실행 기록 기준](execution-observation.md)에 따라 저장된 요청의 순서와 단계별 근거를 표시합니다. 공개 보관 예시는 직접 가져온 기록과 구분합니다. 표본 보고서가 엑셀의 크기와 해시를 담고 있으면 브라우저에서 결과 파일을 대조합니다. 실제 실행의 근거 링크와 성공·실패·미확인을 확인할 수 있습니다.

## 시스템 지도

[시스템 상태](../system-status.md)의 역할과 연결을 표시합니다. 공통 공시 도구, 첫 현금 업무, 결과물, 개발 검증을 살펴보고 역할을 선택해 구현 범위와 기준·코드·테스트 링크를 엽니다. 현금 조회의 세부 흐름과 미결 기준은 시스템 상태 문서에서 볼 수 있습니다.

`dashboard/scripts/system-status.mjs`가 docs 원본에서 화면 데이터를 만듭니다. `npm run docs:generate`로 생성하며 `npm run docs:check`가 커밋된 결과와 원본이 같은지 확인합니다. 배포 커밋으로 근거 링크를 고정합니다. 시스템 상태를 새로 검증하거나 작성할 때는 연결한 원문과 테스트 결과를 확인합니다.

## 개발 이력 확인

대시보드에서 보여주던 개발 현황과 검증 기록은 [이슈·PR](https://github.com/YUJAEYUN/Dartness/pulls), [작업 브리핑](../briefings/index.md), [작업 결과](../work-results.md)에서 확인합니다. 화면과 빌드는 GitHub 상태 스냅샷을 자동으로 조회하지 않습니다. 별도 작업에 스냅샷이 필요하면 기존 `npm run snapshot`을 수동으로 실행할 수 있습니다.

이전 화면의 GitHub 조회·실패 대체 방식과 검증 결과는 [실시간 상태 조회 브리핑](../briefings/0070-dashboard-live-state.md), [빌드 대체 자료 브리핑](../briefings/0071-build-snapshot-fallback.md)에 남아 있습니다. 두 그래프를 도입한 변경은 [대시보드 개편 브리핑](../briefings/0176-dashboard-execution-map.md)에서 확인합니다.

## 실행과 검사

Node.js 24에서 `npm --prefix dashboard ci`와 `npm --prefix dashboard run dev`를 사용합니다. [운영 대시보드](https://dartness.vercel.app/)는 Vercel이 main의 `dashboard`에서 `npm run build`로 만든 `dist`를 배포합니다. 화면은 React·Vite, shadcn 버튼과 React Flow를 사용합니다.

[필수 CI](../guides/ci.md)에서 문서 생성물·린트·Vitest·타입·빌드를 확인합니다. 화면 코드는 [기능별 배치와 참조 방향](dashboard-structure.md)을 따릅니다.
