import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CashReview } from "./CashReview";
import { CashReviewConditionError, parseCashReview } from "./cash-review";
import { parseStoredExecution } from "./trace";
import sample from "./sample.json";

function savedReport() {
  const matched = structuredClone(sample.companies[0]);
  return {
    run_scope: "current_opendart_universe_with_bounded_source_collection",
    survey: {
      run_scope: "provided_universe_and_captured_reports",
      query_type: "cash", target_count: 4, mode: "latest", requested_as_of: "2026-12-03",
      max_age_months: 12, scope: "standalone", minimum_krw: "50000000000",
      companies: [
        { ...matched, current_name: matched.corp_name },
        { corp_code: "00000001", status: "document_non_match" },
        { corp_code: "00000002", status: "needs_review" },
        { corp_code: "00000003", status: "not_processed" },
      ],
      counts: { document_match: 1, document_non_match: 1, needs_review: 1, not_processed: 1 },
    },
    intake: {
      source: "confirmed_runtime_intake",
      conditions: {
        minimum_krw: { value: "50000000000", origin: "request_extraction" },
        mode: { value: "latest", origin: "user_selection" },
        max_age_months: { value: 12, origin: "user_selection" },
        scope: { value: "standalone", origin: "approved_default" },
        universe: { value: "listed_current", origin: "approved_default" },
      },
    },
  };
}

function compactReport() {
  const report = savedReport();
  Object.assign(report.survey.companies[2], {
    current_name: "계양전기",
    review_reason: "same_day_publication_ambiguous",
    candidate_receipts: ["20261116002103", "20261116002257"],
  });
  Object.assign(report.survey.companies[3], {
    current_name: "수집 전 법인",
    review_reason: "source_bundle_missing",
    candidate_receipts: [],
  });
  return {
    ...report,
    schema: "cash-run-review-v1",
    source_report: { bytes: 13248920, sha256: "a".repeat(64) },
    workbook: { bytes: 46366, sha256: "b".repeat(64) },
    workbook_binding: "matching_rows",
  };
}

function selectedReport(input: ReturnType<typeof savedReport>) {
  const [matched] = input.survey.companies;
  if (!("query_result" in matched) || !matched.query_result) throw Error("조건 충족 결과가 필요합니다.");
  return matched.query_result.selected_report;
}

function companyRow(html: string, name: string) {
  return html.match(/<tr>[\s\S]*?<\/tr>/gu)?.find(row => row.includes(name));
}

describe("현금 조회 결과", () => {
  it.each([
    ["missing_file", "DART에서 공시 원문 파일을 찾지 못했습니다."],
    ["api_viewer_amount_mismatch", "재무 API와 DART 화면의 현금 금액이 다릅니다."],
    ["document_viewer_amount_mismatch", "공시 원문과 DART 화면의 현금 금액이 다릅니다."],
    ["cash_statement_amount_mismatch", "재무상태표와 현금흐름표의 기말 현금및현금성자산 금액이 다릅니다."],
    ["no_data", "DART에서 요청한 공시 자료를 찾지 못했습니다."],
  ])("원본과 요약에서 DART의 %s 응답을 해당 회사의 미확인 이유로 표시한다", (code, message) => {
    const raw = savedReport();
    const compact = compactReport();
    Object.assign(raw.survey.companies[2], { current_name: "시험법인", reason: code });
    Object.assign(compact.survey.companies[2], { current_name: "시험법인", review_reason: code, candidate_receipts: [] });
    for (const input of [raw, compact]) {
      const { review } = parseStoredExecution(JSON.stringify(input));
      expect(review?.pending[0]).toMatchObject({ name: "시험법인", status: "needs_review", reason: message });
    }
  });

  describe("같은 공시의 재무상태표와 현금흐름표", () => {
    const cell = {
      amount_krw: "166741090356", as_of: "2026-09-30", unit: "원",
      raw_amount: "166,741,090,356", document_sha256: "a".repeat(64),
    };
    const paired = {
      status: "matched",
      balance_sheet: { ...cell, locator: "BS_S" },
      cash_flow: { ...cell, locator: "CF_S" },
      difference_krw: "0",
    };
    const thousands = { raw_amount: "166,741,090.356", unit: "천원" };

    it("재무 API의 원 표시와 원문 두 표의 천원 표시를 구분한다", () => {
      for (const input of [savedReport(), compactReport()]) {
        const comparison = {
          ...paired,
          balance_sheet: { ...paired.balance_sheet, ...thousands },
          cash_flow: { ...paired.cash_flow, ...thousands },
        };
        Object.assign(selectedReport(input), {
          document_sha256: cell.document_sha256, raw_amount: cell.raw_amount, unit: "원",
          document_amount: comparison.balance_sheet, statement_comparison: comparison,
        });
        expect(parseCashReview(input)?.rows[0].original).toBe("166,741,090.356 천원");
      }
    });

    it.each([
      ["원문 해시", { document_sha256: "b".repeat(64) }],
      ["원문 위치", { locator: "BS_OTHER" }],
      ["표시 단위", thousands],
      ["원문 표기", { raw_amount: "166741090356" }],
    ])("대조 기록과 별도로 저장된 재무상태표의 %s도 일치해야 한다", (_field, change) => {
      const input = savedReport();
      Object.assign(selectedReport(input), {
        document_sha256: cell.document_sha256,
        document_amount: { ...paired.balance_sheet, ...change },
        statement_comparison: paired,
      });
      expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
    });

    it.each([undefined, "", "a".repeat(63), "g".repeat(64)])(
      "두 표가 같은 값을 기록해도 원문 해시가 유효하지 않으면 거절한다 (%s)", digest => {
        for (const input of [savedReport(), compactReport()]) {
          Object.assign(selectedReport(input), { statement_comparison: {
            ...paired,
            balance_sheet: { ...paired.balance_sheet, document_sha256: digest },
            cash_flow: { ...paired.cash_flow, document_sha256: digest },
          } });
          expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
        }
      },
    );

    it("금액이 다른 두 표를 미충족으로 확정한 기록도 거절한다", () => {
      const input = savedReport();
      Object.assign(input.survey.companies[1], {
        query_result: { selected_report: { statement_comparison: { status: "mismatch" } } },
      });
      expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
    });

    it.each([paired, { ...paired, difference_krw: "0E+3" }, { status: "not_compared", reason: "missing_cash_flow" }])(
      "두 금액이 같거나 대조할 표가 없으면 기존 행을 유지한다 ($status)", comparison => {
        const input = savedReport();
        const original = parseCashReview(input)?.rows;
        Object.assign(selectedReport(input), { statement_comparison: comparison });
        expect(parseCashReview(input)?.rows).toEqual(original);
      },
    );

    it.each([
      ["사유가 빠진 충돌", { status: "mismatch" }],
      ["재무상태표 금액 변경", { ...paired, balance_sheet: { ...paired.balance_sheet, amount_krw: "166741090357" } }],
      ["현금흐름표 금액 변경", { ...paired, cash_flow: { ...paired.cash_flow, amount_krw: "166741090357" } }],
      ["원문 금액 변경", { ...paired, cash_flow: { ...paired.cash_flow, raw_amount: "166,741,090,357" } }],
      ["다른 기준일", { ...paired, cash_flow: { ...paired.cash_flow, as_of: "2025-09-30" } }],
      ["다른 원문", { ...paired, cash_flow: { ...paired.cash_flow, document_sha256: "b".repeat(64) } }],
      ["재무상태표 위치 누락", { ...paired, balance_sheet: { ...paired.balance_sheet, locator: undefined } }],
      ["현금흐름표 위치 공백", { ...paired, cash_flow: { ...paired.cash_flow, locator: " " } }],
      ["동일한 위치", { ...paired, cash_flow: { ...paired.cash_flow, locator: " BS_S " } }],
      ["환산액만 같은 다른 단위", { ...paired, cash_flow: { ...paired.cash_flow, ...thousands } }],
      ["두 표의 차이 변경", { ...paired, difference_krw: "1" }],
      ["대조 결과에 한쪽 금액 누락", { ...paired, cash_flow: null }],
      ["미대조 사유 누락", { status: "not_compared" }],
      ["미대조 기록에 차이 포함", { status: "not_compared", difference_krw: "-1" }],
      ["미대조 기록에 금액 포함", { status: "not_compared", cash_flow: { amount_krw: "166741090357" } }],
      ["알 수 없는 대조 상태", { status: "unknown" }],
    ])("충족 결과의 모순을 거절한다 (%s)", (_label, comparison) => {
      for (const input of [savedReport(), compactReport()]) {
        Object.assign(selectedReport(input), { statement_comparison: comparison });
        expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
      }
    });
  });

  it("원문 표시가 서로 모순되면 일반적인 판독 실패와 구분한다", () => {
    for (const input of [savedReport(), compactReport()]) {
      Object.assign(input.survey.companies[2], {
        current_name: "시험법인", review_reason: "cash_source_conflict", candidate_receipts: [],
      });
      const { review } = parseStoredExecution(JSON.stringify(input));
      expect(review?.pending[0].reason).toContain("서로 맞지 않습니다");
    }
  });

  it("기업개황을 받지 못해 이름이 없는 표본도 실패 이유를 확인할 수 있다", () => {
    // Fields retained from the two network failures in sample run 45920266029.
    const input = {
      ...sample, counts: { needs_review: 2 },
      companies: [
        { stock_code: "005290", corp_code: "00118804", status: "needs_review", reason: "network_error" },
        { stock_code: "267270", corp_code: "01205842", status: "needs_review", reason: "network_error" },
      ],
    };
    const { review } = parseStoredExecution(JSON.stringify(input));
    if (!review) throw Error("현금 결과가 필요합니다.");
    expect(review.pending).toHaveLength(2);
    const html = renderToStaticMarkup(<CashReview review={review} />);
    for (const code of ["00118804", "01205842"]) {
      expect(companyRow(html, `법인코드 ${code}`)).toContain("통신");
    }
  });

  it("명부에서 찾지 못한 표본은 요청한 종목코드로 표시하고 다른 결과도 보존한다", () => {
    const missing = { stock_code: "267270", status: "needs_review", reason: "company_not_found_in_registry" };
    const input = {
      ...sample, counts: { document_match: 1, needs_review: 1 },
      companies: [{ ...sample.companies[0], stock_code: "005290" }, missing],
    };
    const { review } = parseStoredExecution(JSON.stringify(input));
    expect(review?.rows).toHaveLength(1);
    expect(review?.pending).toMatchObject([{ name: "종목코드 267270", candidateReceipts: [] }]);
    for (const invalid of ["", "005290", "123456", "26727X"]) {
      missing.stock_code = invalid;
      expect(() => parseCashReview(input)).toThrow();
    }
    missing.stock_code = "267270";
    Object.assign(missing, { corp_code: "invalid" });
    expect(() => parseCashReview(input)).toThrow();
  });

  it.each(["query", "report"])("법인별 최소 금액이 전체 조회 조건과 다르면 거절한다 (%s)", (level) => {
    const input = savedReport();
    const [company] = input.survey.companies;
    if (!("query_result" in company) || !company.query_result) throw Error("법인별 결과가 필요합니다.");
    const target = level === "query" ? company.query_result : selectedReport(input);
    // Both thresholds would include the company. The recorded request must still agree.
    Object.assign(target, { minimum_krw: "50000000001" });
    expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
  });

  it.each([
    ["query", "basis", "consolidated"],
    ["query", "earliest_date", "2026-10-30"],
    ["query", "requested_as_of", "2026-12-02"],
    ["report", "requested_as_of", "2020-12-03"],
    ["report", "request_mode", "as_of"],
    ["report", "is_prior", false],
    ["report", "failure", "cash_source_conflict"],
    ["company", "reason", "document_viewer_amount_mismatch"],
    ["company", "review_reason", "api_viewer_amount_mismatch"],
    ["query", "reason", "api_viewer_amount_mismatch"],
    ["query", "financial_api", { path: "needs_review" }],
    ["query", "financial_api", { difference_krw: "100" }],
    ["report", "viewer_conflict", { difference_krw: "1" }],
    ["report", "table_link", { status: "unverified", failure: "document_viewer_amount_mismatch" }],
  ] as const)("저장한 조회 조건이나 결과가 서로 다르면 거절한다 (%s %s)", (level, field, value) => {
    const input = savedReport();
    const [company] = input.survey.companies;
    if (!("query_result" in company) || !company.query_result) throw Error("법인별 결과가 필요합니다.");
    const target = level === "company" ? company : level === "query" ? company.query_result : selectedReport(input);
    Object.assign(target, { [field]: value });
    expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
  });

  it.each(["assembly", "requested_currency", "confirmed_dates"])(
    "요약하기 전 저장본의 다른 위치에 남은 조건도 대조한다 (%s)", field => {
      const input = savedReport();
      if (field === "assembly") Object.assign(input, { assembly: { minimum_krw: "50000000001" } });
      if (field === "requested_currency") Object.assign(selectedReport(input), { requested_currency: "USD" });
      if (field === "confirmed_dates") Object.assign(input.intake, { confirmed_dates: { earliest_date: "2026-10-30" } });
      expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
    },
  );

  it("조회 조건의 같은 금액은 앞자리나 소수점 뒤의 0과 무관하게 비교한다", () => {
    const input = compactReport();
    input.intake.conditions.minimum_krw.value = "050000000000.00";
    expect(parseCashReview(input)?.rows).toHaveLength(1);
    input.intake.conditions.minimum_krw.value = "050000000000.01";
    expect(() => parseCashReview(input)).toThrow(/조건 출처/u);
  });

  it("공시 원화 참고표는 해당 기말의 환율로 계산해 반 원 미만 차이만 허용한다", () => {
    // Synthetic amounts above Number.MAX_SAFE_INTEGER, from the issuer KRW contract.
    const input = savedReport();
    const selected = selectedReport(input);
    selected.amount_krw = "9007199254740993";
    selected.document_amount = { raw_amount: "9,007,199,254,740,993", unit: "원" };
    const translation = {
      original_amount: "9,007,199,254,740,993", original_unit: "JPY", reference_unit: "KRW",
      closing_rate_krw_per_jpy: "1", rate_period: "2026.01~2026.09", rate_source: "합성 예시",
    };
    Object.assign(selected, { issuer_krw_translation: translation });
    expect(parseCashReview(input)?.rows[0].amount).toBe("90,071,992.54740993");
    translation.original_amount = "9,007,199,254,740,992";
    expect(() => parseCashReview(input)).toThrow(/환산/u);
    selected.amount_krw = "50000000000";
    selected.document_amount.raw_amount = "50,000,000,000";
    Object.assign(translation, { original_amount: "50000000001", closing_rate_krw_per_jpy: "0.99999999999" });
    expect(parseCashReview(input)?.rows[0].amount).toBe("500");
    Object.assign(translation, { original_amount: "100000000001", closing_rate_krw_per_jpy: "0.5" });
    expect(() => parseCashReview(input)).toThrow(/환산/u);
    translation.original_amount = "100000000000";
    translation.rate_period = "2025.01~2025.09";
    expect(() => parseCashReview(input)).toThrow(/환산/u);
  });

  it("원본에 분류 코드가 있으면 과거 오류 문구보다 우선하고 허용한 안내만 표시한다", () => {
    const input = savedReport();
    const company = input.survey.companies[2];
    Object.assign(company, {
      current_name: "검증할 법인", reason: "source_incomplete:cash_column_unavailable:새 표현",
      review_reason: "cash_amount_unit_unresolved",
    });
    expect(parseCashReview(input)?.pending[0]).toMatchObject({ stage: "금액 확인" });
    Object.assign(company, { review_reason: "외부의 자유 입력" });
    expect(parseCashReview(input)?.pending[0]).toMatchObject({ stage: "상세 미기록" });
  });

  it("요청 단계가 없는 전수 결과의 엑셀과 법인별 보류 근거를 확인한다", () => {
    const input = compactReport();
    const { trace, review, reviewFiles } = parseStoredExecution(JSON.stringify(input));
    expect(trace).toBeNull();
    expect(reviewFiles).toEqual({ source: input.source_report, workbook: input.workbook, binding: "matching_rows" });
    if (!review) throw Error("현금 결과가 필요합니다.");
    const html = renderToStaticMarkup(<CashReview review={review} />);
    expect(html).toContain("<strong>1곳</strong>은 금액을 확인하지 못했어요");
    expect(html).toContain("<strong>1곳</strong>은 조회가 끝나지 않았어요");
    expect(html).toContain("확인하지 못한 이유 보기");
    const held = companyRow(html, "계양전기");
    expect(held).toContain("금액을 확인하지 못했어요");
    expect(held).toContain("같은 날 접수된 공시 중 최종 공시를 확정하지 못했습니다.");
    expect(held).toContain("원문 후보");
    expect(held).toContain("https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116002257");
    const unfinished = companyRow(html, "수집 전 법인");
    expect(unfinished).toContain("조회가 끝나지 않았어요");
    expect(unfinished).toContain("이 실행 기록에 처리할 공시 자료가 없습니다.");
  });

  it("조건 충족이 0곳인 기록에서도 금액 미확인과 조회 미완료 건수를 각각 보여 준다", () => {
    const input = compactReport();
    input.survey.companies.shift();
    input.survey.target_count--;
    input.survey.counts.document_match = 0;
    const review = parseCashReview(input);
    if (!review) throw Error("현금 결과가 필요합니다.");
    const html = renderToStaticMarkup(<CashReview review={review} />);
    expect(html).toContain("조건 충족 <strong>0곳</strong>");
    expect(html).toContain("이번 조회에서 조건 충족으로 확인한 법인은 0곳이에요.");
    expect(html).toContain("<strong>1곳</strong>은 금액을 확인하지 못했어요");
    expect(html).toContain("<strong>1곳</strong>은 조회가 끝나지 않았어요");
    expect(html).toContain("확인하지 못한 이유 보기");
  });

  it("압축 기록의 파일 해시 누락, 가짜 요청 단계와 잘못된 원문 후보 식별자를 거절한다", () => {
    const input = compactReport();
    const badCandidate = compactReport();
    Object.assign(badCandidate.survey.companies[2], { candidate_receipts: ["https://example.com/20261116002257"] });
    for (const report of [
      { ...input, workbook: { bytes: 46366, sha256: "invalid" } },
      { ...input, requests: [] },
      badCandidate,
    ]) expect(() => parseStoredExecution(JSON.stringify(report))).toThrow();
  });

  it("BOM이 붙은 보관 JSON에서도 실행 기록과 현금 결과를 함께 읽는다", () => {
    const text = JSON.stringify(sample);
    expect(parseStoredExecution("\uFEFF" + text)).toEqual(parseStoredExecution(text));
  });

  it("공개 보관본의 요청 순서와 두 결과를 같이 읽으며 조건 출처를 추정하지 않는다", () => {
    const { trace, review } = parseStoredExecution(JSON.stringify(sample));
    expect(trace?.steps).toHaveLength(15);
    expect(review?.rows.map(item => item.amount)).toEqual(["1,667.41090356", "1,340.7087"]);
    expect(review?.rows.map(item => item.original)).toEqual(["166,741,090,356 원", "134,070,870 천원"]);
    expect(review?.conditions.every(item => !item.origin)).toBe(true);
    expect(review?.rows.map(item => item.evidenceUrl)).toEqual([
      "https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116000630&dcmNo=11658322&eleId=58&offset=2918733&length=29914&dtd=dart4.xsd#:~:text=166%2C741%2C090%2C356",
      "https://dart.fss.or.kr/report/viewer.do?rcpNo=20261116001470&dcmNo=11660602&eleId=71&offset=4180851&length=33124&dtd=dart4.xsd#:~:text=134%2C070%2C870",
    ]);
    if (!review) throw Error("현금 결과가 필요합니다.");
    const html = renderToStaticMarkup(<CashReview review={review} />);
    expect(html).toContain("<strong>0곳</strong>은 금액을 확인하지 못했어요");
    expect(html).toContain("<strong>0곳</strong>은 조회가 끝나지 않았어요");
  });

  it("이전 보고서의 API 단위만 있는 금액을 원문 표기에 사용하지 않는다", () => {
    const input = structuredClone(sample);
    const selected = input.companies[0].query_result.selected_report;
    Reflect.deleteProperty(selected, "document_amount");
    Reflect.deleteProperty(selected.table_link, "amount_highlight");
    Object.assign(selected, { raw_amount: "166741090356", unit: "원" });
    expect(parseCashReview(input)?.rows[0]).toMatchObject({ original: null, evidenceUrl: null });
  });

  it.each([
    ["근거 위치 누락", { locator: undefined, document_amount: undefined }],
    ["원문 정보가 빈 객체", { document_amount: {} }],
    ["원문 금액이 정확한 API 보고서", { document_amount: { raw_amount: "69,807,545,190", unit: "원" } }],
  ])("%s인 경우에도 최상위 금액과 단위를 대조한다", (_case, fields) => {
    // Modified amount from the first match in the 2026-12-09 run, receipt 20261116002042.
    for (const input of [savedReport(), compactReport()]) {
      const selected = selectedReport(input);
      Object.assign(selected, { amount_krw: "69807545190", raw_amount: "1", unit: "원" }, fields);
      expect(() => parseStoredExecution(JSON.stringify(input))).toThrow(CashReviewConditionError);
    }
  });

  it("원본과 요약에서 원문 환산액이 표시 금액과 1원이라도 다르면 거절한다", () => {
    for (const input of [savedReport(), compactReport()]) {
      const document = Object.assign(selectedReport(input).document_amount, { amount_krw: "166741090356" });
      expect(parseCashReview(input)?.rows[0].original).toBe("166,741,090,356 원");
      document.amount_krw = "166741090355";
      expect(() => parseStoredExecution(JSON.stringify(input))).toThrow(CashReviewConditionError);
    }
  });

  it("API와 원문에 적힌 두 금액을 각각 대조한 뒤 원문 단위를 보여 준다", () => {
    const input = structuredClone(sample);
    const selected = input.companies[1].query_result.selected_report;
    Object.assign(selected, { raw_amount: "134070870000", unit: "원" });
    expect(parseCashReview(input)?.rows[1].original).toBe("134,070,870 천원");
    selected.document_amount.raw_amount = "134,070,869";
    expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
    selected.document_amount.raw_amount = "134,070,870";
    Reflect.deleteProperty(selected, "unit");
    expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
  });

  it("원문 정보가 비어 있으면 거절하고 두 금액 모두 미기록인 예전 자료는 유지한다", () => {
    const input = savedReport();
    const selected = selectedReport(input);
    Object.assign(selected, { document_amount: {} });
    expect(() => parseCashReview(input)).toThrow(CashReviewConditionError);
    Reflect.deleteProperty(selected, "document_amount");
    expect(parseCashReview(input)?.rows[0].original).toBeNull();
  });

  it("현금흐름표 금액의 출처를 조회 기준에 표시한다", () => {
    const input = structuredClone(sample);
    const selected = input.companies[0].query_result.selected_report;
    Reflect.set(selected, "source_statement", "cash_flow");
    const review = parseCashReview(input);
    if (!review) throw Error("현금 결과가 필요합니다.");
    expect(review.rows.map(row => row.cashFlow)).toEqual([true, false]);
    expect(renderToStaticMarkup(<CashReview review={review} />)).toContain("현금흐름표 기말");
  });

  it("이전 보고서에서 숫자 위치가 없으면 확인한 접수번호의 공시를 연결한다", () => {
    const saved = structuredClone(sample);
    for (const company of saved.companies) {
      Reflect.deleteProperty(company.query_result.selected_report.table_link, "amount_highlight");
    }
    const review = parseCashReview(saved);
    if (!review) throw Error("현금 결과가 필요합니다.");
    expect(review.rows[0]).toMatchObject({ original: "166,741,090,356 원", evidenceUrl: null });
    const html = renderToStaticMarkup(<CashReview review={review} />);
    const firstRow = companyRow(html, saved.companies[0].corp_name);
    expect(firstRow).toContain("금액은 확인했어요. 공시에서 숫자 위치를 찾지 못했어요.");
    expect(firstRow).toContain("공시 열기");
    expect(firstRow).toContain('href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000630"');
    expect(firstRow).not.toContain("공시에서 금액 보기");
  });

  it("전수 보고서에 검증한 표가 있으면 그 표를 공시 링크로 연결한다", () => {
    const input = compactReport();
    const [matched] = input.survey.companies;
    if (!("query_result" in matched) || !matched.query_result) throw Error("조건 충족 결과가 필요합니다.");
    const table = matched.query_result.selected_report.table_link;
    Reflect.deleteProperty(table, "amount_highlight");
    const review = parseCashReview(input);
    if (!review) throw Error("현금 결과가 필요합니다.");
    const match = companyRow(renderToStaticMarkup(<CashReview review={review} />), matched.current_name);
    expect(match).toContain("금액은 확인했어요. 공시에서 숫자 위치를 찾지 못했어요.");
    expect(match).toContain("공시 열기");
    expect(match).toContain(`href="${table.url.replaceAll("&", "&amp;")}"`);
    expect(match).not.toContain("공시에서 금액 보기");
  });

  it("표 주소가 선택한 접수번호와 다르면 그 법인의 확정한 공시만 연결한다", () => {
    const input = compactReport();
    const [matched] = input.survey.companies;
    if (!("query_result" in matched) || !matched.query_result) throw Error("조건 충족 결과가 필요합니다.");
    const table = matched.query_result.selected_report.table_link;
    table.url = table.url.replace("20261116000630", "20261116002257");
    const review = parseCashReview(input);
    if (!review) throw Error("현금 결과가 필요합니다.");
    const html = renderToStaticMarkup(<CashReview review={review} />);
    const match = companyRow(html, matched.current_name);
    expect(match).toContain("금액은 확인했어요. 공시에서 숫자 위치를 찾지 못했어요.");
    expect(match).toContain("공시 열기");
    expect(match).toContain('href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000630"');
    expect(match).not.toContain("20261116002257");
    expect(match).not.toContain("공시에서 금액 보기");
    expect(companyRow(html, "계양전기")).toContain('href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116002257"');
  });

  it("확정한 조회 조건과 네 가지 처리 상태를 구분하고 원문 숫자는 펼쳐 볼 수 있다", () => {
    const { trace, review } = parseStoredExecution(JSON.stringify(savedReport()));
    expect(trace).toBeNull();
    expect(review?.conditions.find(item => item.label === "재무 범위")?.origin).toBe("기본 적용");
    expect(review?.conditions.find(item => item.label === "자료 시점")?.origin).toBe("직접 선택");
    expect(review?.conditions.find(item => item.label === "조회 조건")?.origin).toBe("요청에 명시");
    expect(review?.counts).toEqual({ document_match: 1, document_non_match: 1, needs_review: 1, not_processed: 1 });
    expect(review?.rows).toHaveLength(1);
    if (!review) throw Error("현금 결과가 필요합니다.");
    const html = renderToStaticMarkup(<CashReview review={review} />);
    expect(html).toContain("원문 금액 166,741,090,356 원");
    const exact = companyRow(html, sample.companies[0].corp_name);
    expect(exact).toContain("공시에서 금액 보기");
    expect(exact).toContain(`href="${sample.companies[0].query_result.selected_report.table_link.amount_highlight.url.replaceAll("&", "&amp;")}"`);
  });

  it.each([false, true])("공시 원화 참고표와 엔화 원문을 구분하고 공시 숫자 위치가 없는 경우를 표시한다 (API %s)", viaApi => {
    // The JTC public report meets this synthetic display threshold.
    const original = structuredClone(sample.companies[0]);
    const receipt = "20261030000675";
    const yen = "5,140,320,482";
    const translation = {
      original_amount: yen, original_unit: "JPY", reference_unit: "KRW",
      closing_rate_krw_per_jpy: "8.5927", rate_period: "2026.03~2026.08", rate_source: "서울외국환중개의 고시",
    };
    const native = { raw_amount: "44,169,231,806", unit: "원" };
    const selectedReport = {
      ...original.query_result.selected_report, corp_code: "01041828", receipt,
      amount_krw: "44169231806", actual_as_of: "2026-08-31", issuer_krw_translation: translation,
      raw_amount: viaApi ? "44169231806" : native.raw_amount, unit: "원",
      locator: viaApi ? "fnlttSinglAcntAll.json/BS/Cash" : "공시 원화 참고표",
      document_amount: viaApi ? native : undefined,
      table_link: {
        ...original.query_result.selected_report.table_link,
        url: original.query_result.selected_report.table_link.url.replace("20261116000630", receipt),
      },
    };
    const report = {
      ...sample, minimum_krw: "40000000000",
      companies: [{
        ...original, corp_code: "01041828", corp_name: "제이티씨",
        query_result: {
          ...original.query_result, selected_receipt: receipt, selected_report: selectedReport,
        },
      }, sample.companies[1]],
    };
    const review = parseCashReview(report);
    if (!review) throw Error("현금 결과가 필요합니다.");
    expect(review.rows[0]).toMatchObject({
      original: `${yen}엔`, amount: "441.69231806", evidenceUrl: null,
    });
    expect(review.rows[1].evidenceUrl).toBeTruthy();
    const html = renderToStaticMarkup(<CashReview review={review} />);
    expect(html).toContain("원문 금액 5,140,320,482엔");
    expect(html).toContain("공시 원화 참고표 44,169,231,806 원");
    expect(html).toContain("기말환율 1엔당 8.5927원");
    expect(html).toContain("환율 기간 2026.03~2026.08 · 서울외국환중개의 고시");
    expect(html).toContain("금액은 확인했어요. 공시에서 숫자 위치를 찾지 못했어요.");
    const equalClosingPeriods = "2026.03~2026.08 / 2026.06~2026.08";
    selectedReport.issuer_krw_translation = { ...translation, rate_period: equalClosingPeriods };
    expect(parseCashReview(report)?.rows[0].translation?.ratePeriod).toBe(equalClosingPeriods);
    selectedReport.issuer_krw_translation = { ...translation, closing_rate_krw_per_jpy: "0" };
    expect(() => parseCashReview(report)).toThrow("공시 원화 환산 근거가 올바르지 않습니다.");
    selectedReport.issuer_krw_translation = translation;
    selectedReport.amount_krw = "44169231807";
    expect(() => parseCashReview(report)).toThrow(/원문.*금액|금액.*단위/u);
  });

  it("올바른 행만 남아 있더라도 대상 누락·중복·집계 불일치를 거절한다", () => {
    const omitted = savedReport();
    omitted.survey.companies.pop();
    const duplicate = savedReport();
    duplicate.survey.companies[2].corp_code = duplicate.survey.companies[1].corp_code;
    const wrongCount = savedReport();
    wrongCount.survey.counts.document_match++;
    for (const report of [omitted, duplicate, wrongCount]) expect(() => parseCashReview(report)).toThrow();
  });

  it("실행과 다른 조건 출처를 거절하고 금액은 억 원으로 정밀하게 표시한다", () => {
    const wrong = savedReport();
    wrong.intake.conditions.max_age_months.value = 3;
    expect(() => parseCashReview(wrong)).toThrow();
    const precise = structuredClone(sample);
    const result = precise.companies[0].query_result.selected_report;
    result.amount_krw = "9.007199254740993E+15";
    result.document_amount.raw_amount = "9,007,199,254,740,993";
    expect(parseCashReview(precise)?.rows[0].amount).toBe("90,071,992.54740993");
  });

  it.each([
    ["amount_krw", "1000000000", "조건 충족으로 기록된 금액이 조회 기준보다 낮아요."],
    ["actual_as_of", "2028-01-01", "조건 충족으로 기록된 잔액 기준일이 조회 기준일보다 늦어요."],
  ])("충족 행의 %s가 조회 조건을 벗어나면 파일을 거절한다", (field, value, message) => {
    for (const input of [savedReport(), compactReport()]) {
      const matched = input.survey.companies[0];
      if (!("query_result" in matched) || !matched.query_result) throw Error("조건 충족 결과가 필요합니다.");
      Reflect.set(matched.query_result.selected_report, field, value);
      const parse = () => parseStoredExecution(JSON.stringify(input));
      expect(parse).toThrow(CashReviewConditionError);
      expect(parse).toThrow(message);
    }
    const publicSample = structuredClone(sample);
    Reflect.set(publicSample.companies[0].query_result.selected_report, field, value);
    expect(() => parseStoredExecution(JSON.stringify(publicSample))).toThrow(message);
  });

  it("큰 금액에서 원 단위 차이를 비교하고 정확히 기준과 같은 금액을 포함한다", () => {
    const input = compactReport();
    input.survey.minimum_krw = "9007199254740993";
    input.intake.conditions.minimum_krw.value = "9007199254740993";
    const row = selectedReport(input);
    row.amount_krw = "9.007199254740993e15";
    row.document_amount.raw_amount = "9,007,199,254,740,993";
    row.actual_as_of = input.survey.requested_as_of;
    expect(parseCashReview(input)?.rows[0].amount).toBe("90,071,992.54740993");
    row.amount_krw = "9007199254740992";
    row.document_amount.raw_amount = "9,007,199,254,740,992";
    expect(() => parseCashReview(input)).toThrow("조건 충족으로 기록된 금액이 조회 기준보다 낮아요.");
  });

  describe.each([
    { format: "원본 보고서", fixture: () => {
      const input = savedReport();
      return { input, row: selectedReport(input) };
    } },
    { format: "현금 요약", fixture: () => {
      const input = compactReport();
      return { input, row: selectedReport(input) };
    } },
    { format: "공개 보관본", fixture: () => {
      const input = structuredClone(sample);
      return { input, row: input.companies[0].query_result.selected_report };
    } },
  ])("$format", ({ fixture }) => {
    // Synthetic mutations of the public sample, with the other fields intact.
    it.each([
      ["허용 기간보다 이른 잔액", (row: ReturnType<typeof selectedReport>) => { row.actual_as_of = "2025-12-02"; }, /허용 기간/u],
      ["다른 재무 범위", (row: ReturnType<typeof selectedReport>) => { row.basis = "consolidated"; }, /재무 범위/u],
      ["원문과 다른 원화 값", (row: ReturnType<typeof selectedReport>) => { row.amount_krw = "9999999999999"; }, /원문.*금액|금액.*단위/u],
      ["잘못된 원문 단위", (row: ReturnType<typeof selectedReport>) => { row.document_amount.unit = "천원"; }, /원문.*금액|금액.*단위/u],
      ["지원하지 않는 원문 단위", (row: ReturnType<typeof selectedReport>) => { row.document_amount.unit = "JPY"; }, /원문.*단위/u],
      ["원문 금액은 있지만 단위가 빠진", (row: ReturnType<typeof selectedReport>) => { Reflect.deleteProperty(row.document_amount, "unit"); }, /원문.*단위/u],
    ])("%s 입력을 거절한다", (_label, mutate, message) => {
      const { input, row } = fixture();
      mutate(row);
      const parse = () => parseStoredExecution(JSON.stringify(input));
      expect(parse).toThrow(CashReviewConditionError);
      expect(parse).toThrow(message);
    });
  });

  // Calendar examples from docs/specs/common-query-contract.md.
  it.each([
    { anchor: "2026-09-30", months: 0, earliest: "2026-09-30", before: "2026-09-29" },
    { anchor: "2026-09-30", months: 6, earliest: "2026-03-30", before: "2026-03-29" },
    { anchor: "2026-08-31", months: 6, earliest: "2026-02-28", before: "2026-02-27" },
    { anchor: "2024-08-31", months: 6, earliest: "2024-02-29", before: "2024-02-28" },
  ])("허용 시작일을 포함하고 전날은 거절한다 ($anchor / $months)", ({ anchor, months, earliest, before }) => {
    const input = compactReport();
    input.survey.requested_as_of = anchor;
    input.survey.max_age_months = months;
    input.intake.conditions.max_age_months.value = months;
    const row = selectedReport(input);
    row.actual_as_of = earliest;
    expect(parseCashReview(input)?.rows[0].date).toBe(earliest);
    row.actual_as_of = before;
    expect(() => parseCashReview(input)).toThrow(/허용 기간/u);
  });

  it.each([
    ["standalone", "standalone", "법인 자체"],
    ["standalone", "separate", "별도"],
    ["standalone", "individual", "개별"],
    ["consolidated", "consolidated", "연결"],
  ])("%s 요청에서 확인된 %s 범위를 표시한다", (scope, basis, label) => {
    const input = savedReport();
    input.survey.scope = scope;
    input.intake.conditions.scope.value = scope;
    selectedReport(input).basis = basis;
    expect(parseCashReview(input)?.rows[0].basis).toBe(label);
  });

  it("연결 요청에 별도 재무제표 값을 섞지 않는다", () => {
    const input = compactReport();
    input.survey.scope = "consolidated";
    input.intake.conditions.scope.value = "consolidated";
    expect(() => parseCashReview(input)).toThrow(/재무 범위/u);
  });

  it("공개 보관본의 명시적인 별도 범위를 개별로 바꾸면 거절한다", () => {
    const input = structuredClone(sample);
    input.companies[0].query_result.selected_report.basis = "individual";
    expect(() => parseCashReview(input)).toThrow(/재무 범위/u);
  });

  it("억원 단위의 소수 원문도 원 단위까지 정확히 대조한다", () => {
    const input = savedReport();
    const row = selectedReport(input);
    row.amount_krw = "50000000001";
    row.document_amount = { raw_amount: "+500.00000001", unit: "억원" };
    expect(parseCashReview(input)?.rows[0]).toMatchObject({ original: "+500.00000001 억원", amount: "500.00000001" });
    row.amount_krw = "50000000002";
    expect(() => parseCashReview(input)).toThrow(/원문.*금액|금액.*단위/u);
  });

  it("원본과 요약의 보류 이유와 같은 법인의 공식 공시 후보를 동일하게 읽는다", () => {
    const raw = savedReport();
    const compact = compactReport();
    const receipt = "20260323001293";
    const source = { receipt, corp_code: "00000002", source_url: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${receipt}` };
    Object.assign(raw.survey.companies[2], {
      current_name: "검증할 법인",
      reason: "source_incomplete:기간 설명과 금액 열의 대응이 모호합니다",
      query_result: { input_archives: [source, source, { ...source, corp_code: "12345678" }, {
        ...source, receipt: "20261116002257", source_url: "https://example.com/?rcpNo=20261116002257",
      }] },
    });
    Object.assign(compact.survey.companies[2], {
      current_name: "검증할 법인", review_reason: "cash_column_unresolved", candidate_receipts: [receipt],
    });
    const pending = (input: unknown) => parseCashReview(input)?.pending.find(item => item.code === "00000002");
    expect(pending(raw)).toEqual(pending(compact));
    expect(pending(raw)).toMatchObject({ stage: "기간·금액 확인", candidateReceipts: [receipt] });
  });

  it("잘못된 접수번호·호스트·쿼리의 표 주소를 근거 링크로 표시하지 않는다", () => {
    const source = sample.companies[0].query_result.selected_report.table_link.url;
    const bad = [
      source.replace("20261116000630", "20261116001470"),
      source.replace("dart.fss.or.kr", "example.com"),
      `${source}&length=123`,
    ];
    for (const url of bad) {
      const input = structuredClone(sample);
      input.companies[0].query_result.selected_report.table_link.url = url;
      expect(parseCashReview(input)?.rows[0].evidenceUrl).toBeNull();
    }
  });

  it.each([
    { text: "166,741,090,356", valid: true },
    { text: "166741090356", valid: true },
    { text: "166741090,356", valid: false },
  ])("강조 주소와 표시 문자열이 일치해도 쉼표 위치가 잘못되면 강조 링크만 제외한다 ($text)", ({ text, valid }) => {
    const input = compactReport();
    const table = selectedReport(input).table_link;
    const url = `${table.url}#:~:text=${encodeURIComponent(text)}`;
    Object.assign(table.amount_highlight, { text, url });
    expect(parseCashReview(input)?.rows[0]).toMatchObject({
      amount: "1,667.41090356", original: "166,741,090,356 원",
      tableUrl: table.url, evidenceUrl: valid ? url : null,
    });
  });

  it("금액이나 단위가 다르거나 다른 위치를 가리키는 강조 링크는 표시하지 않는다", () => {
    const link = sample.companies[0].query_result.selected_report.table_link;
    const highlight = link.amount_highlight;
    const bad = [
      { ...highlight, url: `${link.url}#:~:text=1` },
      { ...highlight, url: `${highlight.url}&text=1` },
      { ...highlight, url: highlight.url.replace("dart.fss.or.kr", "example.com") },
      { ...highlight, text: "1", url: `${link.url}#:~:text=1` },
      { ...highlight, unit: "천원" },
      { ...highlight, unit: "JPY" },
    ];
    for (const amount_highlight of bad) {
      const input = structuredClone(sample);
      input.companies[0].query_result.selected_report.table_link.amount_highlight = amount_highlight;
      expect(parseCashReview(input)?.rows[0].evidenceUrl).toBeNull();
    }
  });
});
