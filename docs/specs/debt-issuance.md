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

## SQLite에서 쓰는 방법

`from dartness.debt import Filing, IssueRow, save_issues`로 시작합니다. 기존 표를 읽는 단계와 저장 단계를 분리했습니다. 아래 [원문 대조](#sample)처럼 입력 준비자가 XML·표 머리·뷰어를 확인해야 합니다. 저장 함수는 네트워크에 접근하지 않으며 입력한 해시나 링크만으로 원문을 대조했다고 판단하지 않습니다.

1. `Filing`에 공시의 접수번호·제출사 고유번호·접수일·제목·XML 해시를 넣습니다.
2. `IssueRow`에 발행 번호, 발행사 고유번호와 이름, 공시, 주관회사 셀의 XML 줄, 표 위치, 강조 링크, 열 10개, 단위, 검토한 주관사 목록을 원문 순서로 넘깁니다. 열 순서는 발행회사, 증권종류, 발행방법, 발행일자, 권면총액, 이자율, 평가등급, 만기일, 상환여부, 주관회사입니다. 발행일·만기일은 연월일 표기 또는 점으로 구분한 네 자리 연도와 두 자리 월·일을 지원합니다.
3. 표 기준일은 `as_of`에, 별도로 확인한 상호와 발행회사 표기만 `issuer_aliases`에 넣습니다. 붙어 있는 기관명의 경계는 사전 검토가 필요합니다. 저장 시 기관명 공백·법인 기호와 케이비증권의 영문 표기를 맞춰 원문과 대조합니다. 원래 칸은 그대로 보존합니다.
4. Python 3.12의 기본 `sqlite3.connect`로 연 전용 연결에서 `save_issues(db, rows)`를 호출합니다. SQLite 3.38 이상과 JSON 함수가 필요합니다. 진행 중인 트랜잭션이 있으면 호출을 거절합니다. 잘못된 입력이나 제약 위반은 예외로 돌려줍니다. 해당 묶음을 확인하기 전에 결과로 내보내지 않습니다.

| 테이블 | 고유한 단위 | 보호하는 것 |
|---|---|---|
| `debt_filing` | 접수번호 | 같은 접수번호의 제출사·제출일·제목·원문 해시 충돌 차단 |
| `debt_issue` | 발행 번호 | 종류·모집 방식·발행일·만기·원화 총액·이자율 표기의 변경 차단 |
| `debt_manager` | 발행 번호와 주관사 표기 | 같은 참여의 중복 방지, 기존 건의 주관사 목록 변경 차단 |
| `debt_evidence` | 접수번호와 XML 줄 | 제출사와 발행사가 다른 연결 차단, 다른 공시에 반복된 근거 보존 |

예를 들어 특정 주관사가 참여한 발행의 총액은 아래처럼 발행 건에서 집계합니다. 조회 대상 이름은 매개변수로 전달합니다. 결과는 해당 표본에서 주관한 발행의 총액이며 그 기관의 인수액과 구분합니다.

```sql
SELECT count(*) AS issues, sum(amount_krw) AS total_krw
FROM debt_issue AS i
WHERE EXISTS (
    SELECT 1 FROM debt_manager AS m
    WHERE m.issue_id = i.issue_id AND m.manager = ?
);
```

공개 테스트 [삼양식품 사례](https://github.com/YUJAEYUN/Dartness/blob/main/tests/debt/test_issue_store.py)는 `python -m pytest -q tests/debt`로 실행합니다.

<a id="sample"></a>
## 23개사 표본 대조

2026년 12월 17일, 기존 조사에서 제출사가 직접 발행하고 하나증권 또는 하나금융투자가 주관회사에 적힌 113행을 검토했습니다. 대상은 전체 시장의 발행 목록이나 신규 검증용 표본이 아닙니다. 원문과 결과 파일은 공개 저장소에 올리지 않습니다.

- 독립 검토자가 저장된 XML 23개에서 고유번호·표지·기준일·단위·열 제목과 10개 셀을 읽고 저장된 뷰어의 행과 대조했습니다. [동원모빌리티의 상호 변경](https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116000248&dcmNo=11657379&eleId=5&offset=22350&length=5821&dtd=dart4.xsd#:~:text=2026.06.29) 등 발행 당시 표기를 확인했습니다.
- 대상 행마다 이번 표본용 발행 번호를 부여했습니다. 같은 발행사·종류·발행일·금액의 8쌍을 만기 등으로 구분했습니다. 여러 보고서에서 발행의 동일성을 자동 판정한 결과는 아닙니다.
- 113행 모두 필드 대조 후 저장했습니다. 85행에 한 곳, 28행에 여러 곳이 적혀 있어 주관사 참여는 총 225건입니다. 하나증권 표기 109행, 하나금융투자 표기 4행입니다. 표본의 권면총액은 7조 5,431억 원입니다. 발행 시점은 2015~2026년에 걸쳐 있습니다.
- 같은 자료를 역순으로 다시 저장해 발행·근거·참여 건수와 금액을 비교했습니다. 행별 금액·통화 단위·발행 조건·기관·원문 위치를 독립 검토 결과와 대조하고 SQLite 무결성과 외래 키를 검사했습니다.
- 23개 공시의 대상 밖 표기에는 같은 10개 셀의 반복 후보 49행, 다른 회사 발행 9행, 하나은행 1행, ‘하나’로만 적힌 2행이 있었습니다. 약칭만으로 기관을 정하거나 이들을 113행에 추가하지 않았습니다.

강조 문구가 저장된 화면에서 한 번만 나온 경우는 39행입니다. 나머지 74행 중 25행은 전체 열로 구분할 수 있고 49행은 같은 행이 두 번 나옵니다. 따라서 절·표 순번과 XML 줄을 함께 제공합니다. 실시간 브라우저의 강조 위치는 확인하지 않았습니다.

표의 만기일과 상환 표기가 예상과 달라도 현재 잔액을 계산하지 않습니다. 날짜가 지난 미상환과 만기 전 상환 표기를 포함해 원래 칸을 보존했습니다. 이번 대조로 최신 유효 공시, 상환 상태, 기관별 인수액, 표본 밖 누락 여부를 확정하지 않습니다.
