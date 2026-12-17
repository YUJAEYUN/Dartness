# 채무증권 발행과 주관 이력

공시에서 “누가 발행했는가”, “어느 증권사가 주관했는가”, “누가 얼마를 인수했는가”는 서로 다른 질문입니다. 첫 저장 범위는 원문을 확인한 **채무증권 발행실적**입니다. 주관회사 열은 발행 건별 참여 근거입니다. 인수액, 현재 고객 여부, 영업 가능성을 이 열에서 추정하지 않습니다.

## 금융 용어와 관계

[FIBO](https://github.com/edmcouncil/fibo)는 금융 용어와 관계를 정의합니다. 아래 개념을 참고해 공시에서 따로 관리할 대상을 정했습니다. 국내 공시의 용어와 일대일 대응을 전제하지 않습니다.

| 대상 | 의미와 관계 | 참고한 정의 |
|---|---|---|
| 당사자 | 법인·기관은 같은 주체라도 거래마다 역할이 달라집니다. 법인 이름과 DART 고유번호를 구분하고 과거 상호의 근거를 남깁니다. | [BusinessEntity](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/BE/LegalEntities/LegalPersons.rdf#L105), [Issuer](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/FBC/FinancialInstruments/FinancialInstruments.rdf#L339) |
| 상품·계약과 사건 | 채권, 그 채권의 모집·발행·상환을 구분합니다. 같은 날 같은 금액을 발행해도 회차나 만기가 다를 수 있습니다. | [FinancialInstrument](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/FBC/FinancialInstruments/FinancialInstruments.rdf#L269), [DebtOffering](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/SEC/Debt/DebtInstruments.rdf#L248) |
| 참여 역할 | 발행사·주관회사·인수인·판매사·보관기관을 구분합니다. 주관사 선정과 실제 발행도 구분합니다. | [SecurityUnderwriter](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/SEC/Securities/SecuritiesIssuance.rdf#L502) |
| 금액·시점 | 발행 권면총액, 기관별 인수액, 기준일의 미상환액은 각각 다른 값입니다. 통화·표시 단위와 실제 기준일을 보존합니다. | [MonetaryAmount](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/FND/Accounting/CurrencyAmount.rdf#L272), [hasAsOfDate](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/FND/DatesAndTimes/FinancialDates.rdf#L509), [hasOutstandingAmount](https://github.com/edmcouncil/fibo/blob/33a92cd34285d532c158da97bb42add089f135d3/FBC/DebtAndEquities/Debt.rdf#L1363) |

공시 버전, 표의 위치, 확인한 값과 역할, 검증 사유와 조회 범위는 [Dartness 근거 기준](agent-work-contract.md#result-evidence)을 따릅니다. [다른 업무](query-types.md)도 이 구분을 활용하되 해당 업무의 금액·기간·역할을 먼저 정합니다. 예를 들어 RP가 현금 합계에 이미 포함되면 다시 더하지 않습니다. 상품명만으로 판매사를 정하지 않습니다.

## 저장 기준

```mermaid
flowchart LR
    A[실제 발행사] -->|발행| B[발행 건과 원화 권면총액]
    B -->|여러 곳 가능| C[주관회사 참여]
    D[제출 법인] --> E[공시 버전]
    E --> F[발행실적 원문 행]
    F -->|여러 공시가 같은 건을 증명| B
```

- **발행 건**은 검토자가 구분한 식별 번호로 관리합니다. 접수번호와 줄 번호는 근거의 주소로만 씁니다. 같은 거래가 반복되면 같은 발행 번호를 넘깁니다. 건별 동일성이 불명확하면 별도 검토에 남깁니다.
- **직접 발행만** 받습니다. 제출사와 발행사 고유번호가 일치하고, 발행회사 칸이 명칭 또는 근거를 대조한 표기와 맞아야 합니다. 계열사 발행, 단순 언급, 주관사 선정, 미확인 비교 자료는 제외합니다.
- **주관회사**는 해당 건의 표기별로 한 번만 연결합니다. 여러 기관의 참여를 빠뜨리거나 같은 이름을 반복할 수 없습니다. 과거 이름과 현재 이름은 보존합니다. 조회 시 근거가 있는 이름을 함께 검색할 수 있습니다. 같은 이름을 전 기간에 걸친 법인 식별자로 쓰지 않습니다.
- **금액**은 [단위 변환](amounts.md)을 거친 양의 원 단위 정수만 받습니다. 발행 건마다 한 번만 더합니다. 기관별 인수 금액은 별도 근거가 필요합니다.
- **원문**은 접수번호, 제출사, 접수일, 보고서명, XML 전체의 SHA-256, 실제 줄과 절, 강조 링크, 원래 열과 단위를 보존합니다. 공시마다 상환 표기가 달라질 수 있습니다. 최신 상환 여부를 자동 판단하지 않습니다.
- **재실행**은 동일한 입력이면 결과가 같습니다. 기존 발행 번호에 다른 조건이나 역할을 덮어쓰거나 동일한 근거를 다른 발행에 연결하려 하면 그 묶음 전체를 취소합니다. 정정·철회 적용, 외부 저장소, 자동 수집은 별도 범위입니다.

## 확인할 사례

삼양식품의 2026년 4월 24일 발행은 [900억 원](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116001082&dcmNo=11659515&eleId=81&offset=2467623&length=65228&dtd=dart4.xsd#:~:text=3.888)과 [1,100억 원](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116001082&dcmNo=11659515&eleId=81&offset=2467623&length=65228&dtd=dart4.xsd#:~:text=4.005)입니다. 주관사 참여는 6회지만 총액은 2,000억 원입니다. 같은 회사 2024년 4월 17일의 [2026년 만기](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116001082&dcmNo=11659515&eleId=81&offset=2467623&length=65228&dtd=dart4.xsd#:~:text=4.057)와 [2027년 만기](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116001082&dcmNo=11659515&eleId=81&offset=2467623&length=65228&dtd=dart4.xsd#:~:text=4.063)는 각각 500억 원입니다. 금액만으로 중복을 지우면 절반이 사라집니다.
