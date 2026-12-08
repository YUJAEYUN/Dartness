import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CashReview } from "./CashReview";
import { parseCashReview } from "./cash-review";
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

describe("현금 조회 결과", () => {
  it("BOM이 붙은 보관 JSON에서도 실행 기록과 현금 결과를 함께 읽는다", () => {
    const text = JSON.stringify(sample);
    expect(parseStoredExecution("\uFEFF" + text)).toEqual(parseStoredExecution(text));
  });

  it("공개 보관본의 요청 순서와 두 결과를 같이 읽으며 조건 출처를 추정하지 않는다", () => {
    const { trace, review } = parseStoredExecution(JSON.stringify(sample));
    expect(trace?.steps).toHaveLength(15);
    expect(review?.rows.map(item => item.amount)).toEqual(["1,667.41090356", "1,340.7087"]);
    expect(review?.rows.every(item => item.table)).toBe(true);
    expect(review?.rows.map(item => item.original)).toEqual(["166,741,090,356 원", "134,070,870 천원"]);
    expect(review?.conditions.every(item => !item.origin)).toBe(true);
    expect(review?.rows.map(item => decodeURIComponent(item.textFragment))).toEqual([
      "#:~:text=현금및현금성자산,166,741,090,356",
      "#:~:text=현금및현금성자산,134,070,870",
    ]);
  });

  it("이전 보고서의 API 단위만 있는 금액을 원문 표기에 사용하지 않는다", () => {
    const input = structuredClone(sample);
    Reflect.deleteProperty(input.companies[0].query_result.selected_report, "document_amount");
    expect(parseCashReview(input)?.rows[0]).toMatchObject({ original: null, textFragment: "" });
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
    expect(html).toContain("DART 해당 표 열기");
    expect(html).toContain("166%2C741%2C090%2C356");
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

  it("잘못된 접수번호·호스트·쿼리의 표 링크를 공시 전체 링크로 대체한다", () => {
    const source = sample.companies[0].query_result.selected_report.table_link.url;
    const bad = [
      source.replace("20261116000630", "20261116001470"),
      source.replace("dart.fss.or.kr", "example.com"),
      `${source}&length=123`,
    ];
    for (const url of bad) {
      const input = structuredClone(sample);
      input.companies[0].query_result.selected_report.table_link.url = url;
      expect(parseCashReview(input)?.rows[0]).toMatchObject({
        table: false, source: "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000630", textFragment: "",
      });
    }
  });
});
