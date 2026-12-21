# 작업 결과 확인

완료 근거·추가 결정·병합 후 발견한 문제를 확인하는 기록입니다. 이 표와 연결한 GitHub 이슈·PR에서 확인합니다. 요구사항의 원본은 관련 docs입니다.

## 읽는 방법

기록 단위는 PR입니다. 브리핑이 있는 PR 중 아래 기록이 있는 범위를 보여 줍니다. 전체 저장소 작업이나 전체 이슈의 성공률이 아닙니다. 하나의 이슈가 여러 PR로 이어질 수 있으므로 PR 수를 작업 수로 해석하지 않습니다.

- 완료 조건: 조건별 확인됨·미충족·미확인을 구분하고 검사·이슈·PR 근거를 연결합니다. CI 통과만으로 요구사항 전체 충족을 뜻하지 않습니다.
- 사람의 개입: 처음 목표를 합의한 뒤 추가 결정·설정·수정이 필요했는지 기록합니다. 있음·없음·미기록 중 하나입니다. 개입 시간과 횟수는 측정하지 않습니다.
- 병합 후 문제: 기록한 확인일에 알려진 문제를 있음·없음·미기록으로 구분합니다. 있음은 제품 회귀뿐 아니라 배포 장애도 포함하며 설명에 종류와 후속 조치를 적습니다. 없음은 관측한 범위에 한하며 앞으로 문제가 없다는 보장이 아닙니다.

기록이 있는 PR에는 완료 조건 한 개 이상과 사람의 개입·병합 후 문제 각 한 줄이 필요합니다. 표에 없는 PR은 미기록입니다. 미기록은 없음이나 성공이 아닙니다. 오래된 자료를 현재 CI 상태로 표시하지 않으며 이 기록은 배포 커밋에 고정됩니다.

## 작성과 검사

아래 표만 실행 기록 원본입니다. 확인일은 한국 날짜입니다. PR·이슈 번호는 브리핑과 같아야 하고 같은 PR·구분·내용은 중복 기록하지 않습니다. 근거는 이 저장소의 이슈·PR·검사 실행·커밋·코드 링크를 사용합니다. 미확인·미기록이라도 무엇을 확인하지 못했는지 관련 작업에 연결합니다. 비밀값·전체 대화·내부 법인 목록은 기록하지 않습니다.

브리핑에는 변경 목적·주요 선택을 남기고, 이 표에는 결과와 근거만 남깁니다. 새 작업은 완료 조건이 정해진 뒤 필요한 행을 추가하고 검증 후 상태를 갱신합니다. 병합·배포 뒤에만 확인할 수 있는 결과는 미확인으로 두며, 확인 근거를 얻은 후 후속 PR에서 갱신할 수 있습니다. CI 통과가 근거 링크 내용의 진실성을 증명하지는 않습니다.

기존 npm run docs:generate가 표를 화면 JSON으로 만들고 docs:check가 원본과 생성물 일치를 검사합니다. 형식·상태 조합·중복·브리핑 연결·안전한 링크를 검사하며 근거의 의미와 사람의 개입 누락을 자동 판정하지 않습니다. 자동 승인·위임 정책·점수·성공률·시간 절감률은 추가하지 않습니다. 우선 두 PR 사례에서 사용하고 반복되는 실패가 생길 때 검사나 기록 항목을 보강합니다.

## 실행 기록

| PR | 이슈 | 확인일 | 구분 | 확인할 내용 | 결과 | 근거 |
|---|---|---|---|---|---|---|
| 275 | 274 | 2026-12-21 | 완료 조건 | 원문과 XBRL 차이, 중복 항목과 재개 시 근거 누락을 보류하거나 차단 | 확인됨 | [회귀 검사](https://github.com/YUJAEYUN/Dartness/pull/275) |
| 275 | 274 | 2026-12-21 | 완료 조건 | 새 전수 실행에서 모든 법인 판정 | 미확인 | [재현과 실제 조회 구분](https://github.com/YUJAEYUN/Dartness/issues/274) |
| 275 | 274 | 2026-12-21 | 사람의 개입 | 사용자가 자료 유무와 첨부 변경은 신뢰할 수 있는 근거를 기준으로 처리하도록 위임 | 있음 | [작업 조건](https://github.com/YUJAEYUN/Dartness/issues/274) |
| 275 | 274 | 2026-12-21 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/275) |
| 273 | 272 | 2026-12-21 | 완료 조건 | 저장 목록의 기존 2,719곳에서 후보 접수번호 유지, 9곳 추가 선택 | 확인됨 | [검증 기록](https://github.com/YUJAEYUN/Dartness/pull/273) |
| 273 | 272 | 2026-12-21 | 사람의 개입 | 사용자가 두 보고서의 근거를 모두 대조한 한 쌍에 한해 다른 날 분기 정정을 허용 | 있음 | [작업 조건](https://github.com/YUJAEYUN/Dartness/issues/272) |
| 273 | 272 | 2026-12-21 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/273) |
| 271 | 270 | 2026-12-21 | 완료 조건 | 보류 145곳 재조사, 86곳에서 최신 보고서 추가 선택, 기존 2,633곳의 접수번호 유지 | 확인됨 | [재검증 기록](https://github.com/YUJAEYUN/Dartness/pull/271) |
| 271 | 270 | 2026-12-21 | 사람의 개입 | 사용자가 철회·정정으로 멈춘 145곳부터 조사하도록 요청 | 있음 | [작업 조건](https://github.com/YUJAEYUN/Dartness/issues/270) |
| 271 | 270 | 2026-12-21 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/271) |
| 268 | 267 | 2026-12-21 | 완료 조건 | 저장한 목록 8개에서 늦게 보인 공시 1건 확인, 미달을 포함한 전수 판정 검사와 보류 시 최종 파일 발행 차단 | 확인됨 | [도구와 검증 사례](https://github.com/YUJAEYUN/Dartness/pull/268) |
| 268 | 267 | 2026-12-21 | 사람의 개입 | 사용자가 한 곳도 놓치지 않도록 전수 결과의 발행 조건을 강화하도록 요청 | 있음 | [작업 조건](https://github.com/YUJAEYUN/Dartness/issues/267) |
| 268 | 267 | 2026-12-21 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/268) |
| 265 | 264 | 2026-12-17 | 완료 조건 | 이동 전 테스트 2,122개와 정답 자료 유지, 잘못된 의존성 및 파일 목록 누락 검사 | 확인됨 | [구조 검사와 이동 내역](https://github.com/YUJAEYUN/Dartness/pull/265) |
| 265 | 264 | 2026-12-17 | 사람의 개입 | 작업 범위 결정 후 추가 판정 변경 없음 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/264) |
| 265 | 264 | 2026-12-17 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/265) |
| 263 | 262 | 2026-12-17 | 완료 조건 | 저장된 23개사 113행을 대조하고 중복 재실행을 검사 | 확인됨 | [표본 검증](https://github.com/YUJAEYUN/Dartness/pull/263) |
| 263 | 262 | 2026-12-17 | 사람의 개입 | 초기 범위 결정 후 추가 판정 변경 없음 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/262) |
| 263 | 262 | 2026-12-17 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/263) |
| 199 | 121 | 2026-12-08 | 완료 조건 | 실제 다섯 법인의 12개월 목록에서 월별 요청과 전체 기간 요청의 결과 일치 확인 | 확인됨 | [실제 목록 대조](https://github.com/YUJAEYUN/Dartness/actions/runs/48067382370) |
| 199 | 121 | 2026-12-08 | 사람의 개입 | 기존 현금 조회 기준으로 전수 검증을 수행 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 199 | 121 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/199) |
| 197 | 195 | 2026-12-08 | 완료 조건 | 저장한 JTC 원문에서 기말환율과 원화 참고표를 대조하고 500억 원 미충족 판정 | 확인됨 | [원문과 검증](https://github.com/YUJAEYUN/Dartness/pull/197) |
| 197 | 195 | 2026-12-08 | 사람의 개입 | 공시에 공개한 원화 참고표를 어떤 조건으로 사용할지 결정 | 있음 | [조회 기준](https://github.com/YUJAEYUN/Dartness/issues/195) |
| 197 | 195 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/197) |
| 194 | 121 | 2026-12-08 | 완료 조건 | 합성 공시에서 전체 목록을 한 번 받아 법인별 조회와 같은 현금 판정·엑셀 생성 | 확인됨 | [검증 PR](https://github.com/YUJAEYUN/Dartness/pull/194) |
| 194 | 121 | 2026-12-08 | 사람의 개입 | 기존 최신 현금 기준에서 공시 목록의 수집 방식을 시험 | 없음 | [검증 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 194 | 121 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/194) |
| 192 | 190 | 2026-12-08 | 완료 조건 | 경동나비엔·KG케미칼 최신 원문과 실제 뷰어 확인, 전체 목록 재생과 엑셀 대조 | 확인됨 | [실제 원문과 뷰어](https://github.com/YUJAEYUN/Dartness/actions/runs/47998517976) |
| 192 | 190 | 2026-12-08 | 사람의 개입 | 이전 기간 첨부 수정을 처리하는 조회 기준을 사용자가 선택 | 있음 | [결정 기록](https://github.com/YUJAEYUN/Dartness/issues/190) |
| 192 | 190 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/192) |
| 191 | 189 | 2026-12-08 | 완료 조건 | 경방·경동제약 저장 원문에서 표시일과 속성 일치, 500억 원 조건 충족·미충족을 수정 전후 재생 | 확인됨 | [원문 대조 및 검사](https://github.com/YUJAEYUN/Dartness/pull/191) |
| 191 | 189 | 2026-12-08 | 사람의 개입 | 기존 날짜 확인 기준 안에서 표기 형식을 보완 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/189) |
| 191 | 189 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/191) |
| 188 | 121 | 2026-12-08 | 완료 조건 | 하루치 전체 목록 22페이지를 받고 삼성전자와 동진쎄미켐의 법인별 목록과 대조 | 확인됨 | [성공 실행](https://github.com/YUJAEYUN/Dartness/actions/runs/47997278709) |
| 188 | 121 | 2026-12-08 | 사람의 개입 | 실제 조회에 쓸 가용 호출 한도 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 188 | 121 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/188) |
| 180 | 179 | 2026-12-08 | 완료 조건 | 선택 공시와 원문이 어긋나면 추가 조회·금액 확정 전에 보류, 삼성전자 저장 재생의 엑셀 대조 | 확인됨 | [동작 검증](https://github.com/YUJAEYUN/Dartness/pull/180) |
| 180 | 179 | 2026-12-08 | 완료 조건 | 필수 PR·main CI와 운영 배포 | 미확인 | [병합 후 확인 기록](https://github.com/YUJAEYUN/Dartness/issues/179) |
| 180 | 179 | 2026-12-08 | 사람의 개입 | 공시 연결과 반례 검증 범위 합의 이후 추가 결정 없음 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/179) |
| 180 | 179 | 2026-12-08 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/180) |
| 176 | 175 | 2026-12-07 | 완료 조건 | 공개 보관 기록 15건·엑셀 원본, 그래프 선택과 파일 해시 대조 | 확인됨 | [화면 검증](https://github.com/YUJAEYUN/Dartness/pull/176) |
| 176 | 175 | 2026-12-07 | 완료 조건 | 필수 PR·main CI 및 운영 화면 반영 | 미확인 | [배포 확인 기록](https://github.com/YUJAEYUN/Dartness/issues/175) |
| 176 | 175 | 2026-12-07 | 사람의 개입 | 실행 경로와 시스템 지도 중심 개편을 합의한 뒤 추가 결정 없음 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/175) |
| 176 | 175 | 2026-12-07 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/176) |
| 174 | 173 | 2026-12-07 | 완료 조건 | 별도 에이전트가 합성 목록에서 유형자산 공시를 골라 원문 XML 확인 | 확인됨 | [사용성 검증](https://github.com/YUJAEYUN/Dartness/pull/174) |
| 174 | 173 | 2026-12-07 | 완료 조건 | 필수 PR·main CI 및 운영 브리핑 반영 | 미확인 | [병합 후 확인 기록](https://github.com/YUJAEYUN/Dartness/issues/173) |
| 174 | 173 | 2026-12-07 | 사람의 개입 | 목록·원문 도구 우선 진행 승인 이후 추가 결정 없음 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/173) |
| 174 | 173 | 2026-12-07 | 병합 후 문제 | 병합 후 관측 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/174) |
| 171 | 170 | 2026-12-07 | 완료 조건 | 새 업무 기준·금융/계약 예시 보존·낡은 제안 삭제·독립 문서 검토 | 확인됨 | [문서 검토](https://github.com/YUJAEYUN/Dartness/pull/171) |
| 171 | 170 | 2026-12-07 | 사람의 개입 | 업무 수행 중심의 방향과 안 맞는 문서 삭제 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/170) |
| 171 | 170 | 2026-12-07 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/171) |
| 169 | 168 | 2026-12-07 | 완료 조건 | 기존 관련230검사·역참조와 IO 금지의 정상/반례 구조14검사 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/169) |
| 169 | 168 | 2026-12-07 | 완료 조건 | 전체 회귀·독립 리뷰·최종 CI·운영 반영 | 미확인 | [최종 검증](https://github.com/YUJAEYUN/Dartness/pull/169) |
| 169 | 168 | 2026-12-07 | 사람의 개입 | 역할별 구조와 지속되는 자동 제약 적용 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/168) |
| 169 | 168 | 2026-12-07 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/169) |
| 167 | 166 | 2026-12-07 | 완료 조건 | 구현 전 두 경로48사례 고정·공통8경계·독립 관련113검사 | 확인됨 | [검사 진행](https://github.com/YUJAEYUN/Dartness/pull/167) |
| 167 | 166 | 2026-12-07 | 사람의 개입 | 동작을 유지하는 중복 제거 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/166) |
| 167 | 166 | 2026-12-07 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/167) |
| 165 | 164 | 2026-12-07 | 완료 조건 | 합성 null/큰 예산·제공기관 중단·BOM·저장/재개·미처리·명부 미완성 검사 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/165) |
| 165 | 164 | 2026-12-07 | 완료 조건 | 실제 신규 대량 호출·한도 소진·전수 결과는 별도 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 165 | 164 | 2026-12-07 | 사람의 개입 | 검증용 고정 상한 제거와 DART 응답 중단 승인 | 있음 | [작업 기준](https://github.com/YUJAEYUN/Dartness/issues/164) |
| 165 | 164 | 2026-12-07 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/165) |
| 163 | 121 | 2026-12-04 | 완료 조건 | 새 실제2곳 원문/API/표/엑셀 독립 일치와 단위 메모 오프라인 수정 | 확인됨 | [실행](https://github.com/YUJAEYUN/Dartness/actions/runs/47292257294) |
| 163 | 121 | 2026-12-04 | 완료 조건 | 전수 처리·누락/보류·실제 재개·Excel 앱 렌더링은 별도 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 163 | 121 | 2026-12-04 | 사람의 개입 | 실제 사례/전수 평가 진행 요청. 기존 표본 예산 유지 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/pull/163) |
| 163 | 121 | 2026-12-04 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/163) |
| 162 | 161 | 2026-12-04 | 완료 조건 | 합성 최신 기간·과거 ZIP 미요청·최신 실패·지정일·저장 재개 검사 | 확인됨 | [검사와 구현](https://github.com/YUJAEYUN/Dartness/pull/162) |
| 162 | 161 | 2026-12-04 | 완료 조건 | 신규 실제 DART·속도 향상・전수 정확도는 별도 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 162 | 161 | 2026-12-04 | 사람의 개입 | 최신 공시·관련 정정 검증 시 무관한 과거 원문 필수 조건 변경 승인 | 있음 | [작업 기준](https://github.com/YUJAEYUN/Dartness/issues/161) |
| 162 | 161 | 2026-12-04 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/162) |
| 160 | 159 | 2026-12-04 | 완료 조건 | 합성 12개월·추가 페이지·저장 재생·재개·누적 예산 검사 | 확인됨 | [검사와 구현](https://github.com/YUJAEYUN/Dartness/pull/160) |
| 160 | 159 | 2026-12-04 | 완료 조건 | 신규 실제 DART·전수 금액 검증은 별도 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 160 | 159 | 2026-12-04 | 사람의 개입 | 월별 분할·전체 상한을 유지한 최소 변경 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/159) |
| 160 | 159 | 2026-12-04 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/160) |
| 158 | 157 | 2026-12-04 | 완료 조건 | 원천/관측·누적 예약·같은 실행 재개·중복 소비 차단·누적 엑셀 합성 검사 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/158) |
| 158 | 157 | 2026-12-04 | 완료 조건 | 실제 원격 CAS/복구·DART 전수·날짜 넘는 재개는 별도 | 미확인 | [지원 범위](https://github.com/YUJAEYUN/Dartness/issues/157) |
| 158 | 157 | 2026-12-04 | 사람의 개입 | 진행 저장·재개부터 구현 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/157) |
| 158 | 157 | 2026-12-04 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/158) |
| 156 | 155 | 2026-12-04 | 완료 조건 | 확정 조건·기존 수집·최신/지정일·API 선택·검토 시트/엑셀·오류/미처리 보존 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/156) |
| 156 | 155 | 2026-12-04 | 완료 조건 | 실제 신규 DART·전수 재개・신규 서식 정확도는 별도 | 미확인 | [지원 범위](https://github.com/YUJAEYUN/Dartness/issues/155) |
| 156 | 155 | 2026-12-04 | 사람의 개입 | 남은 기능 구현 요청. 기준·한도 변경 없음 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/155) |
| 156 | 155 | 2026-12-04 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/156) |
| 154 | 153 | 2026-12-04 | 완료 조건 | 누락 질문·금액 환산·날짜·기본값·응답 해시·오프라인 CLI 연결 검사 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/154) |
| 154 | 153 | 2026-12-04 | 완료 조건 | 실제 자연어 정확도·버튼 클릭・자동 수집·전수 엑셀은 별도 | 미확인 | [지원 범위](https://github.com/YUJAEYUN/Dartness/issues/153) |
| 154 | 153 | 2026-12-04 | 사람의 개입 | 자연어 시작·누락 조건 버튼 선택과 기존 런타임 우선 방향 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/153) |
| 154 | 153 | 2026-12-04 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/154) |
| 152 | 151 | 2026-12-03 | 완료 조건 | 셀 선택·경쟁 금융 근거 보류·분할 전달·기존 명령/엑셀·네이티브6응답 평가 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/152) |
| 152 | 151 | 2026-12-03 | 완료 조건 | 신규 실제 서식 정확도·최신/전수 자동 검수·전체 권한 격리는 별도 | 미확인 | [범위](https://github.com/YUJAEYUN/Dartness/blob/main/docs/evaluations/cash-cell-review-2026.md) |
| 152 | 151 | 2026-12-03 | 사람의 개입 | 기능 우선과 원문 검수의 선택/코드 검증 방향 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/151) |
| 152 | 151 | 2026-12-03 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/152) |
| 150 | 149 | 2026-12-03 | 완료 조건 | 저장 실행 형식·실제15요청 예제·관측 순서/상세·입력 검증 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/150) |
| 150 | 149 | 2026-12-03 | 완료 조건 | Cloud 실시간·실제 Claude 수집·판단 이유/부모 관계는 별도 | 미확인 | [관측 범위](https://github.com/YUJAEYUN/Dartness/blob/main/docs/design/execution-observation.md) |
| 150 | 149 | 2026-12-03 | 사람의 개입 | 기존 런타임의 실제 경로·근거를 시각적으로 확인하도록 요청 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/149) |
| 150 | 149 | 2026-12-03 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/150) |
| 148 | 147 | 2026-12-03 | 완료 조건 | 기존 공개 두 법인 실제 API11/웹4·원문/표/엑셀 금액 일치·15응답 해시 대조 | 확인됨 | [실제 실행](https://github.com/YUJAEYUN/Dartness/actions/runs/47037792946) |
| 148 | 147 | 2026-12-03 | 완료 조건 | 전수·신규 독립 정확도·Excel 데스크톱 렌더링은 별도 | 미확인 | [평가 범위](https://github.com/YUJAEYUN/Dartness/blob/main/docs/evaluations/sample-financial-api-2026.md) |
| 148 | 147 | 2026-12-03 | 사람의 개입 | 소수 법인 실제 API 연결 검증 진행 요청 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/147) |
| 148 | 147 | 2026-12-03 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/148) |
| 146 | 145 | 2026-12-03 | 완료 조건 | 최신 선택·API 단일 호출·기존 예산·비교기간·충돌·JSON/엑셀 연결 검사 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/146) |
| 146 | 145 | 2026-12-03 | 완료 조건 | 신규 실제 DART·전수 금액·배포 후 확인은 별도 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 146 | 145 | 2026-12-03 | 사람의 개입 | 공식 재무 API 연결 진행 요청. 추가 기준 변경 없음 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/145) |
| 146 | 145 | 2026-12-03 | 병합 후 문제 | 병합 전이며 장기 관찰하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/146) |
| 144 | 142 | 2026-12-02 | 완료 조건 | API/원문·뷰어 금액 충돌 보류·정확한 차이 보존·엑셀 미출력 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/144) |
| 144 | 142 | 2026-12-02 | 사람의 개입 | 기존 금액 차이 합의를 적용하는 수정. 추가 기준 변경 없음 | 없음 | [기존 요구사항](https://github.com/YUJAEYUN/Dartness/blob/main/docs/specs/requirements.md) |
| 144 | 142 | 2026-12-02 | 병합 후 문제 | 장기 관찰은 아직 수행하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/144) |
| 143 | 142 | 2026-12-02 | 완료 조건 | 공식 API 현금·같은 원문 검사·fallback·기존 명령/엑셀 연결 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/143) |
| 143 | 142 | 2026-12-02 | 완료 조건 | 신규 실제 DART·최신/전수 조회·새 법인 정확도 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 143 | 142 | 2026-12-02 | 사람의 개입 | 공식 재무 API 현금 구현을 선택 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/142) |
| 143 | 142 | 2026-12-02 | 병합 후 문제 | API 금액 충돌의 원문 대체가 기존 보류 기준과 다름. PR144로 정정 | 있음 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/143) |
| 141 | 140 | 2026-12-02 | 완료 조건 | 공시·법인 패키지·처리 분리·기존 CLI/공개 함수/로직 유지 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/141) |
| 141 | 140 | 2026-12-02 | 사람의 개입 | 다음 구조 정리 진행 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/140) |
| 141 | 140 | 2026-12-02 | 병합 후 문제 | 장기 관찰은 아직 수행하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/141) |
| 139 | 138 | 2026-12-02 | 완료 조건 | 현금 내부 패키지·기존 명령·로직/금액/출력 보존 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/139) |
| 139 | 138 | 2026-12-02 | 사람의 개입 | Python 폴더 구조 정리 승인 | 있음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/issues/138) |
| 139 | 138 | 2026-12-02 | 병합 후 문제 | 장기 관찰은 아직 수행하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/139) |
| 137 | 136 | 2026-12-02 | 완료 조건 | 법인 자체 일반 기준·원문 확인·기존 금융/출력 보존 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/137) |
| 137 | 136 | 2026-12-02 | 완료 조건 | 새 실제 전수 조회·전체 에이전트 격리 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 137 | 136 | 2026-12-02 | 사람의 개입 | 별도/개별 미확인 시 법인 자체 표시 승인 | 있음 | [선택 기록](https://github.com/YUJAEYUN/Dartness/issues/136) |
| 137 | 136 | 2026-12-02 | 병합 후 문제 | 장기 관찰은 아직 수행하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/137) |
| 135 | 126 | 2026-12-02 | 완료 조건 | 명시적 저장 응답 CLI 재생·코드 우선·금융 보류·세 열 엑셀·모델/네트워크0 검사 | 확인됨 | [연결 검사와 범위](https://github.com/YUJAEYUN/Dartness/pull/135) |
| 135 | 126 | 2026-12-02 | 완료 조건 | 실제 제한된 모델 실행·추가 신규 원문 평가·최신/전수 실행 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 135 | 126 | 2026-12-02 | 사람의 개입 | 이 재생 연결은 기존 Codex Cloud와 승인한 범위로 수행. 이후 전수 제약의 선택은 별도 이슈136 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/pull/135) |
| 135 | 126 | 2026-12-02 | 병합 후 문제 | 병합 전 기록으로 이후 문제는 아직 미기록 | 미기록 | [진행 기록](https://github.com/YUJAEYUN/Dartness/pull/135) |
| 134 | 133 | 2026-12-02 | 완료 조건 | 목표·결정·흐름도·범위별 검증·진행 PR과 접힌 상세, 원본 연결 및 기본 데스크톱 이동 | 확인됨 | [변경과 검사](https://github.com/YUJAEYUN/Dartness/pull/134) |
| 134 | 133 | 2026-12-02 | 사람의 개입 | 실행 환경 정보 요청에 사용자가 현재 Codex Cloud로 개발 중이라고 답변, 화면 정책 추가 승인은 요청하지 않음 | 있음 | [진행과 범위](https://github.com/YUJAEYUN/Dartness/pull/134) |
| 134 | 133 | 2026-12-02 | 병합 후 문제 | 병합 전 기록으로 이후 문제는 아직 미기록 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/134) |
| 132 | 126 | 2026-12-01 | 완료 조건 | 실제 읽기 도구와 루트/입력 쓰기·호스트 시험 자료·외부 연결 차단, 독립 진단 재현 | 확인됨 | [실행 근거](https://github.com/YUJAEYUN/Dartness/pull/132) |
| 132 | 126 | 2026-12-01 | 완료 조건 | 전체 Work 에이전트 도구 격리와 자동 전수 연결 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 132 | 126 | 2026-12-01 | 사람의 개입 | Mermaid 설명 및 대시보드 개편 검토 요청을 반영, 화면 개편 구현은 후속 | 있음 | [요청과 범위](https://github.com/YUJAEYUN/Dartness/pull/132) |
| 132 | 126 | 2026-12-01 | 병합 후 문제 | 병합 전 기록으로 이후 문제는 아직 미기록 | 미기록 | [진행 기록](https://github.com/YUJAEYUN/Dartness/pull/132) |
| 131 | 126 | 2026-12-01 | 완료 조건 | 현재 Work 도구 설정·별도 Codex CLI 초기화 실패와 근거 대조 | 확인됨 | [설정과 검토](https://github.com/YUJAEYUN/Dartness/pull/131) |
| 131 | 126 | 2026-12-01 | 완료 조건 | 현재 Codex의 실제 쓰기 차단·제한 상태의 새 두 세션·경로 격리 | 미확인 | [실행 환경 제약](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 131 | 126 | 2026-12-01 | 사람의 개입 | 사용자가 현재 Claude Code 미사용을 확인해 전용 설정 제외 | 있음 | [변경 범위](https://github.com/YUJAEYUN/Dartness/pull/131) |
| 131 | 126 | 2026-12-01 | 병합 후 문제 | 병합 전 기록이며 이후 문제는 아직 미기록 | 미기록 | [진행 기록](https://github.com/YUJAEYUN/Dartness/pull/131) |
| 129 | 126 | 2026-12-01 | 완료 조건 | 원문 잘림·조각 경계 이동 거절과 신규/재사용 실제 원문 대조 | 확인됨 | [평가 근거](https://github.com/YUJAEYUN/Dartness/pull/129) |
| 129 | 126 | 2026-12-01 | 완료 조건 | 실제 권한 격리·Claude Code·자동 전수 연결 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 129 | 126 | 2026-12-01 | 완료 조건 | 병합·main CI·운영 배포 | 확인됨 | [완료 근거](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 129 | 126 | 2026-12-01 | 사람의 개입 | 새 공시·권한 검증 진행 승인. 추가 금융 기준 결정 없음 | 있음 | [합의한 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 129 | 126 | 2026-12-01 | 병합 후 문제 | 병합 후 장기 관찰은 아직 수행하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/129) |
| 128 | 126 | 2026-12-01 | 완료 조건 | 고정 입력·응답 전달·세션/해시/합의 검사와 실제 Codex 한 쌍 연결 | 확인됨 | [실행 근거](https://github.com/YUJAEYUN/Dartness/pull/128) |
| 128 | 126 | 2026-12-01 | 완료 조건 | 권한 격리·새 법인 정확도·Claude Code 실제 실행 | 미확인 | [남은 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 128 | 126 | 2026-12-01 | 완료 조건 | 병합·main CI·운영 배포 | 확인됨 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/128) |
| 128 | 126 | 2026-12-01 | 사람의 개입 | 별도 API를 사용하지 않고 네이티브 서브에이전트 사용으로 확정 | 있음 | [합의한 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 128 | 126 | 2026-12-01 | 병합 후 문제 | 아직 병합 전 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/128) |
| 127 | 126 | 2026-11-30 | 완료 조건 | 원문 선택 계약·기존 현금 검증 연결·합성 실패 검사 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/127) |
| 127 | 126 | 2026-11-30 | 완료 조건 | 실제 모델 실행기 격리·원문 의미 해석 정확도 평가 | 미확인 | [미완료 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 127 | 126 | 2026-12-01 | 완료 조건 | 병합・main CI・운영 배포 | 확인됨 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/127) |
| 127 | 126 | 2026-11-30 | 사람의 개입 | KRX 제외와 API/원문/해석 책임을 사용자와 확정 | 있음 | [합의한 범위](https://github.com/YUJAEYUN/Dartness/issues/126) |
| 127 | 126 | 2026-11-30 | 병합 후 문제 | 아직 병합 전 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/127) |
| 125 | 121 | 2026-11-30 | 완료 조건 | 현재 전체 명부 2,770곳·선택 두 법인 원문/기간/단위/현금/엑셀 대조 | 확인됨 | [실제 실행](https://github.com/YUJAEYUN/Dartness/actions/runs/46335338691) |
| 125 | 121 | 2026-11-30 | 완료 조건 | 보관 응답 41개 해시·전체 대상 보존·API/웹 예산과 실행 시간 대조 | 확인됨 | [실제 평가](https://github.com/YUJAEYUN/Dartness/pull/125) |
| 125 | 121 | 2026-11-30 | 완료 조건 | 병합·운영 배포 | 미확인 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/125) |
| 125 | 121 | 2026-11-30 | 사람의 개입 | 수천 회 실제 실행 예산을 사용자에게 확인받아 승인 후 한 번 실행 | 있음 | [실행 범위 기록](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 125 | 121 | 2026-11-30 | 병합 후 문제 | 병합 전이며 아직 관측하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/125) |
| 124 | 121 | 2026-11-30 | 완료 조건 | 명부/현금 실행 동시 선택·계수·날짜·오류·진행 기록 보존 | 확인됨 | [구현과 검사](https://github.com/YUJAEYUN/Dartness/pull/124) |
| 124 | 121 | 2026-11-30 | 완료 조건 | 공개 20개 법인 80회·동시 4개 제한 비교 | 확인됨 | [실제 실행](https://github.com/YUJAEYUN/Dartness/actions/runs/46333774588) |
| 124 | 121 | 2026-11-30 | 완료 조건 | 병합·main CI·운영 JS의 병합 SHA/브리핑 반영 | 확인됨 | [기존 검증 근거](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 124 | 121 | 2026-11-30 | 사람의 개입 | 이번 진행 승인 후 추가 판단 없음 | 없음 | [진행 범위](https://github.com/YUJAEYUN/Dartness/pull/124) |
| 124 | 121 | 2026-11-30 | 병합 후 문제 | 병합 전이며 아직 관측하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/124) |
| 123 | 121 | 2026-11-27 | 완료 조건 | 공개 20개 법인 80회 속도 비교와 실패 중단 검사 | 확인됨 | [실제 비교](https://github.com/YUJAEYUN/Dartness/actions/runs/45945216872) |
| 123 | 121 | 2026-11-30 | 완료 조건 | 병합·main CI·운영 배포와 새 브리핑 반영 | 확인됨 | [기존 병합 후 근거](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 123 | 121 | 2026-11-27 | 사람의 개입 | 확대 비교 합의 후 추가 결정 없음 | 없음 | [작업 범위](https://github.com/YUJAEYUN/Dartness/pull/123) |
| 123 | 121 | 2026-11-27 | 병합 후 문제 | 병합 전이며 아직 관측하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/123) |
| 122 | 121 | 2026-11-27 | 완료 조건 | 공식 제약 구분과 8회 소수 비교, 운영 명부 기준 유지 | 확인됨 | [공식 안내·실험 근거](https://github.com/YUJAEYUN/Dartness/pull/122) |
| 122 | 121 | 2026-11-27 | 완료 조건 | 병합·main CI·운영 JS의 병합 SHA/새 브리핑 반영 | 확인됨 | [병합 후 검증](https://github.com/YUJAEYUN/Dartness/issues/121) |
| 122 | 121 | 2026-11-27 | 사람의 개입 | 소수 비교 범위 안에서 추가 결정 없음 | 없음 | [범위·결과](https://github.com/YUJAEYUN/Dartness/pull/122) |
| 122 | 121 | 2026-11-27 | 병합 후 문제 | 병합 전이며 아직 관측하지 않음 | 미기록 | [PR 상태](https://github.com/YUJAEYUN/Dartness/pull/122) |
| 70 | 69 | 2026-11-24 | 완료 조건 | 화면 열기·버튼에서 최신 상태 조회, 실패 시 이전 자료 유지 | 확인됨 | [테스트·검증 결과](https://github.com/YUJAEYUN/Dartness/pull/70) |
| 70 | 69 | 2026-11-24 | 완료 조건 | 병합 직후 운영 배포 성공 | 미충족 | [GitHub HTTP 403으로 배포 실패, PR 71에서 복구](https://github.com/YUJAEYUN/Dartness/issues/69) |
| 70 | 69 | 2026-11-24 | 사람의 개입 | 배포 로그 제공 및 저장본 대체 배포 정책의 추가 승인 필요 | 있음 | [추가 결정과 장애 기록](https://github.com/YUJAEYUN/Dartness/issues/69) |
| 70 | 69 | 2026-11-24 | 병합 후 문제 | 배포 장애: GitHub 403으로 기존 화면 유지. PR 71에서 복구했고 DART 추출 회귀는 아님 | 있음 | [장애와 복구 근거](https://github.com/YUJAEYUN/Dartness/issues/69) |
| 71 | 69 | 2026-11-24 | 완료 조건 | 최신 조회 실패 시 유효한 저장본만 사용, 잘못된 저장본·쓰기 오류는 실패 | 확인됨 | [추가 테스트와 변경](https://github.com/YUJAEYUN/Dartness/pull/71) |
| 71 | 69 | 2026-11-24 | 완료 조건 | 운영 배포 및 새 화면·최신 GitHub 조회 확인 | 확인됨 | [배포 커밋과 운영 확인](https://github.com/YUJAEYUN/Dartness/issues/69) |
| 71 | 69 | 2026-11-24 | 사람의 개입 | PR 70 장애 뒤 대체 배포 정책을 승인받은 후 구현. 별도 개입 횟수·시간은 미측정 | 있음 | [정책 승인 범위](https://github.com/YUJAEYUN/Dartness/pull/71) |
| 71 | 69 | 2026-11-24 | 병합 후 문제 | 운영 확인에서 새 문제는 관측하지 못했으나 이후 지속 감시는 하지 않음 | 없음 | [관측한 범위와 한계](https://github.com/YUJAEYUN/Dartness/issues/69) |
| 87 | 86 | 2026-11-25 | 완료 조건 | 한도 내 실제 전체 연결과 결과 파일·등록 ZIP 해시·중복·날짜·출처 대조 | 확인됨 | [실제 전체 실행](https://github.com/YUJAEYUN/Dartness/actions/runs/45529060769) |
| 87 | 86 | 2026-11-25 | 완료 조건 | 최종 병합·운영 반영 | 확인됨 | [최종 근거 기록](https://github.com/YUJAEYUN/Dartness/issues/86) |
| 87 | 86 | 2026-11-25 | 사람의 개입 | 사전 점검 결과 파일을 사용자가 첨부. 전체 결과는 GitHub 연결 도구로 확보. 개입 시간 미측정 | 있음 | [진행 기록](https://github.com/YUJAEYUN/Dartness/issues/86) |
| 87 | 86 | 2026-11-25 | 병합 후 문제 | 병합 전 기록으로 이후 문제는 아직 확인 전 | 미기록 | [작업 PR](https://github.com/YUJAEYUN/Dartness/pull/87) |
