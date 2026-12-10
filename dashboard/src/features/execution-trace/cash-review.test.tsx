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

function companyRow(html: string, name: string) {
  return html.match(/<tr>[\s\S]*?<\/tr>/gu)?.find(row => row.includes(name));
}

describe("현금 조회 결과", () => {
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
    expect(parseCashReview(input)?.rows[0]).toMatchObject({ original: null, evidenceUrl: null });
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

  it("공시 원화 참고표와 엔화 원문을 구분하고 공시 숫자 위치가 없는 경우를 표시한다", () => {
    // The JTC public report meets this synthetic display threshold.
    const original = structuredClone(sample.companies[0]);
    const receipt = "20261030000675";
    const yen = "5,140,320,482";
    const translation = {
      original_amount: yen, original_unit: "JPY", reference_unit: "KRW",
      closing_rate_krw_per_jpy: "8.5927", rate_period: "2026.03~2026.08", rate_source: "서울외국환중개의 고시",
    };
    const native = { raw_amount: "44,169,231,806", unit: "원" };
    for (const viaApi of [false, true]) {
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
    }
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
    precise.companies[0].query_result.selected_report.amount_krw = "9.007199254740993E+15";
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
    const matched = input.survey.companies[0];
    if (!("query_result" in matched) || !matched.query_result) throw Error("조건 충족 결과가 필요합니다.");
    input.survey.minimum_krw = "9007199254740993";
    input.intake.conditions.minimum_krw.value = "9007199254740993";
    const row = matched.query_result.selected_report;
    row.amount_krw = "9.007199254740993e15";
    row.actual_as_of = input.survey.requested_as_of;
    expect(parseCashReview(input)?.rows[0].amount).toBe("90,071,992.54740993");
    row.amount_krw = "9007199254740992";
    expect(() => parseCashReview(input)).toThrow();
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
