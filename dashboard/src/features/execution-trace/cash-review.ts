const statuses = ["document_match", "document_non_match", "needs_review", "not_processed"] as const;
type Outcome = typeof statuses[number];
type Conditions = { label: string; value: string; field?: string; origin?: string }[];
type IssuerKrwTranslation = {
  originalAmount: string; referenceAmount: string; closingRate: string; ratePeriod: string; rateSource: string;
};
type CashRow = {
  code: string; name: string; amount: string; date: string; basis: string;
  original: string | null; receipt: string; evidenceUrl: string | null;
  translation: IssuerKrwTranslation | null; cashFlow: boolean;
};
export type CashReview = {
  conditions: Conditions; counts: Record<Outcome, number>; total: number; rows: CashRow[];
  sample: boolean; stopped: boolean;
};

const origins = new Map([
  ["request_extraction", "요청에 명시"], ["user_selection", "직접 선택"], ["approved_default", "기본 적용"],
]);
const bases = new Map([
  ["standalone", "법인 자체"], ["separate", "별도"], ["individual", "개별"], ["consolidated", "연결"],
]);
const wonUnitScale = new Map([["원", 0], ["천원", 3], ["백만원", 6], ["억원", 8]]);
function money(value: unknown, scale = 0): string {
  const parts = typeof value === "string" && /^(\d+)(?:\.(\d+))?(?:e([+-]?\d{1,3}))?$/i.exec(value);
  if (!parts || value.length > 48 || Math.abs(Number(parts[3] ?? 0)) > 24) throw Error("현금 금액 기록이 올바르지 않습니다.");
  const digits = parts[1] + (parts[2] ?? "");
  const point = parts[1].length + Number(parts[3] ?? 0) + scale - 8;
  const whole = point > 0 ? digits.padEnd(point, "0").slice(0, point) : "0";
  const fraction = ("0".repeat(Math.max(-point, 0)) + digits.slice(Math.max(point, 0))).replace(/0+$/, "");
  return BigInt(whole).toLocaleString("ko-KR") + (fraction ? `.${fraction}` : "");
}
function date(value: unknown): string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error("현금 기준일이 필요합니다.");
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp) || new Date(timestamp).toISOString().slice(0, 10) !== value) throw Error("현금 기준일이 올바르지 않습니다.");
  return value;
}
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error("현금 결과 객체가 필요합니다.");
  return value as Record<string, unknown>;
}
function name(value: unknown): string {
  if (typeof value !== "string" || !value.trim() || value.length > 200) throw Error("법인명이 올바르지 않습니다.");
  return value;
}
function amountLink(value: unknown, receipt: string, amount: string): string | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const link = record(value);
  if (link.status !== "verified_table_section" || typeof link.url !== "string") return null;
  let url: URL;
  try { url = new URL(link.url); } catch { return null; }
  if (url.origin !== "https://dart.fss.or.kr" || url.pathname !== "/report/viewer.do" ||
      url.username || url.password || url.hash || url.href !== link.url) return null;
  const params = url.searchParams;
  const locations = ["dcmNo", "eleId", "offset", "length"];
  if (params.size !== 6 || params.get("rcpNo") !== receipt || params.get("dtd") !== "dart4.xsd" ||
      locations.some(key => !/^\d{1,10}$/.test(params.get(key) ?? "")) || Number(params.get("length")) < 1) return null;
  const highlight = link.amount_highlight;
  if (!highlight || typeof highlight !== "object" || Array.isArray(highlight)) return null;
  const { text, unit, url: target } = record(highlight);
  const scale = typeof unit === "string" ? wonUnitScale.get(unit) : undefined;
  if (scale === undefined || typeof text !== "string" || text.length > 48 ||
      !/^\d+(?:,\d{3})*(?:\.\d+)?$/.test(text)) return null;
  const expected = `${url.href}#:~:text=${encodeURIComponent(text)}`;
  return target === expected && money(text.replaceAll(",", ""), scale) === amount ? expected : null;
}
function issuerKrwTranslation(value: unknown, referenceAmount: string | null): IssuerKrwTranslation | null {
  if (value === undefined) return null;
  const proof = record(value);
  const { original_amount: originalAmount, closing_rate_krw_per_jpy: closingRate,
    rate_period: ratePeriod, rate_source: rateSource } = proof;
  if (!referenceAmount || proof.original_unit !== "JPY" || proof.reference_unit !== "KRW" ||
      typeof originalAmount !== "string" || originalAmount.length > 64 ||
      !/^\+?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.0+)?$/.test(originalAmount) ||
      typeof closingRate !== "string" || closingRate.length > 32 ||
      !/^\d+(?:\.\d+)?(?:e[+-]?\d{1,2})?$/i.test(closingRate) || Number(closingRate) <= 0 ||
      typeof ratePeriod !== "string" || ratePeriod.length > 200 ||
      !ratePeriod.split(" / ").every(period => /^\d{4}\.(?:0[1-9]|1[0-2])~\d{4}\.(?:0[1-9]|1[0-2])$/.test(period)) ||
      typeof rateSource !== "string" || !rateSource.trim() || rateSource.length > 200) {
    throw Error("공시 원화 환산 근거가 올바르지 않습니다.");
  }
  return { originalAmount, referenceAmount, closingRate, ratePeriod, rateSource };
}
function row(company: Record<string, unknown>, code: string, sample: boolean): CashRow {
  const query = record(company.query_result);
  const found = record(query.selected_report);
  const { receipt } = found;
  const statement = found.source_statement;
  if (statement !== undefined && statement !== "cash_flow" && statement !== "balance_sheet") {
    throw Error("금액이 나온 재무제표 기록이 올바르지 않습니다.");
  }
  const basis = typeof found.basis === "string" ? bases.get(found.basis) : undefined;
  if (typeof receipt !== "string" || !/^\d{14}$/.test(receipt) || query.selected_receipt !== receipt ||
      found.corp_code !== code || query.status !== "document_match" || found.status !== "document_match" ||
      found.currency !== "KRW" || !basis) throw Error("충족 결과와 공시의 식별자가 일치해야 합니다.");
  const original = found.document_amount === undefined
    ? (typeof found.locator === "string" && !found.locator.startsWith("fnlttSinglAcntAll.json/") ? found : null)
    : record(found.document_amount);
  const raw = original && typeof original.raw_amount === "string" && /^[+\d,.-]{1,48}$/.test(original.raw_amount)
    && typeof original.unit === "string" && wonUnitScale.has(original.unit)
    ? `${original.raw_amount} ${original.unit}` : null;
  const translation = issuerKrwTranslation(found.issuer_krw_translation, original?.unit === "원" ? raw : null);
  const amount = money(found.amount_krw);
  return {
    code, name: name(sample ? company.corp_name : company.current_name), amount,
    date: date(found.actual_as_of), basis, original: translation ? `${translation.originalAmount}엔` : raw,
    receipt, translation, cashFlow: statement === "cash_flow",
    evidenceUrl: translation ? null : amountLink(found.table_link, receipt, amount),
  };
}

function conditionRows(data: Record<string, unknown>, sample: boolean): Conditions {
  const scope = sample ? data.basis : data.scope;
  const basis = typeof scope === "string" ? bases.get(scope) : undefined;
  const mode = sample ? "latest" : data.mode;
  if (!basis || (mode !== "latest" && mode !== "as_of") || typeof data.max_age_months !== "number" ||
      !Number.isSafeInteger(data.max_age_months) || data.max_age_months < 0) throw Error("현금 조회 조건이 올바르지 않습니다.");
  const conditions = [
    { label: "조회 조건", value: `현금및현금성자산 ${money(data.minimum_krw)}억 원 이상`, field: "minimum_krw" },
    { label: "자료 시점", value: mode === "latest" ? "법인별 최신 자료" : "지정한 기준일", field: "mode" },
    { label: "기준 날짜", value: date(sample && typeof data.query_executed_at === "string"
      ? new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date(data.query_executed_at))
      : data.requested_as_of), field: mode === "as_of" ? "as_of" : undefined },
    { label: "이전 자료 허용", value: data.max_age_months ? `${data.max_age_months.toLocaleString("ko-KR")}개월` : "정확히 일치", field: "max_age_months" },
    { label: "재무 범위", value: basis, field: "scope" },
  ];
  if (sample) conditions.push({ label: "조회 대상", value: `공개 표본 ${Array.isArray(data.companies) ? data.companies.length : 0}곳`, field: undefined });
  else conditions.push({ label: "조회 대상", value: "실행일 현재 상장법인", field: "universe" });
  return conditions;
}

export function parseCashReview(input: unknown): CashReview | null {
  if (!input || typeof input !== "object" || Array.isArray(input)) return null;
  const root = record(input);
  const sample = root.scope === "explicit_live_sample_not_market_universe";
  const survey = root.run_scope === "current_opendart_universe_with_bounded_source_collection";
  if (!sample && !survey) return null;
  const data = sample ? root : record(root.survey);
  const total = sample && Array.isArray(root.stocks) ? root.stocks.length : data.target_count;
  if (!Array.isArray(data.companies) || !data.companies.length || data.companies.length !== total ||
      (!sample && (data.query_type !== "cash" || data.run_scope !== "provided_universe_and_captured_reports")))
    throw Error("보고서 대상 수와 법인 목록이 일치해야 합니다.");
  const observed = { document_match: 0, document_non_match: 0, needs_review: 0, not_processed: 0 };
  const seen = new Set<string>();
  const rows: CashRow[] = [];
  for (const value of data.companies) {
    const company = record(value);
    const code = company.corp_code;
    const status = statuses.find(item => item === company.status);
    if (typeof code !== "string" || !/^\d{8}$/.test(code) || seen.has(code) || !status) throw Error("법인 상태를 중복 없이 구분해야 합니다.");
    seen.add(code);
    observed[status]++;
    if (status === "document_match") rows.push(row(company, code, sample));
  }
  const counts = record(data.counts);
  if (statuses.some(status => (sample ? counts[status] ?? 0 : counts[status]) !== observed[status]))
    throw Error("법인 상태 집계와 결과 행이 일치해야 합니다.");
  const conditions = conditionRows(data, sample);
  if (root.intake !== undefined) {
    const intake = record(root.intake);
    if (intake.source !== "confirmed_runtime_intake") throw Error("지원하지 않는 조회 조건 기록입니다.");
    const values = record(intake.conditions);
    const expected = { minimum_krw: data.minimum_krw, mode: data.mode, as_of: data.requested_as_of,
      max_age_months: data.max_age_months, scope: data.scope, universe: "listed_current" };
    for (const item of conditions) {
      if (!item.field || !Object.hasOwn(expected, item.field)) continue;
      const condition = record(values[item.field]);
      const origin = typeof condition.origin === "string" ? origins.get(condition.origin) : undefined;
      if (!origin || condition.value !== expected[item.field as keyof typeof expected]) throw Error("조건 출처와 실행 조건이 일치해야 합니다.");
      item.origin = origin;
    }
  }
  return { conditions, counts: observed, total: data.companies.length, rows, sample, stopped: typeof root.stop_reason === "string" };
}
