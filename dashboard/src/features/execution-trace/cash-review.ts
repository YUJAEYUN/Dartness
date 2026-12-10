const statuses = ["document_match", "document_non_match", "needs_review", "not_processed"] as const;
export const CASH_REVIEW_SCHEMA = "cash-run-review-v1";
type Outcome = typeof statuses[number];
type Conditions = { label: string; value: string; field?: string; origin?: string }[];
type IssuerKrwTranslation = {
  originalAmount: string; referenceAmount: string; closingRate: string; ratePeriod: string; rateSource: string;
};
type CashRow = {
  code: string; name: string; amount: string; date: string; basis: string;
  original: string | null; receipt: string; evidenceUrl: string | null; tableUrl: string | null;
  translation: IssuerKrwTranslation | null; cashFlow: boolean;
};
type PendingRow = {
  code: string; name: string; status: "needs_review" | "not_processed";
  stage: string; reason: string; candidateReceipts: string[];
};
export type CashReview = {
  conditions: Conditions; counts: Record<Outcome, number>; total: number; rows: CashRow[];
  pending: PendingRow[]; sample: boolean; stopped: boolean;
};

const conditionMessages = {
  amount: "조건 충족으로 기록된 금액이 조회 기준보다 낮아요.",
  date: "조건 충족으로 기록된 잔액 기준일이 조회 기준일보다 늦어요.",
  age: "조건 충족으로 기록된 잔액 기준일이 조회 허용 기간보다 이전이에요.",
  scope: "조건 충족으로 기록된 재무 범위가 조회 조건과 달라요.",
  sourceAmount: "원문 금액과 단위를 환산한 값이 표시 금액과 달라요.",
  sourceUnit: "기록한 원문 금액과 단위를 확인할 수 없어요.",
};

export class CashReviewConditionError extends Error {
  constructor(field: keyof typeof conditionMessages) {
    super(conditionMessages[field]);
  }
}

const origins = new Map([
  ["request_extraction", "요청에 명시"], ["user_selection", "직접 선택"], ["approved_default", "기본 적용"],
]);
const bases = new Map([
  ["standalone", "법인 자체"], ["separate", "별도"], ["individual", "개별"], ["consolidated", "연결"],
]);
const wonUnitScale = new Map([["원", 0], ["천원", 3], ["백만원", 6], ["억원", 8]]);
const directReviewReasons = new Map([
  ["archive_hash_mismatch", ["원문 수집", "보관한 원문 파일이 수집 기록과 일치하지 않습니다."]],
  ["basis_scope_mismatch", ["재무제표 확인", "요청한 재무 범위와 준비한 자료가 다릅니다."]],
  ["company_limit_reached", ["조회 대기", "이번 실행에서 처리할 법인 수 한도에 도달했습니다."]],
  ["correction_pair_evidence_required", ["정정 확인", "원본과 정정본을 연결할 공식 근거가 부족합니다."]],
  ["issuer_reference_unverified", ["금액 확인", "같은 공시의 원화 환산 근거를 확인하지 못했습니다."]],
  ["no_periodic_sources_in_captured_history", ["공시 찾기", "수집한 기간의 목록에서 정기공시를 찾지 못했습니다."]],
  ["provider_stopped", ["수집 중단", "DART 조회가 중단되어 이 법인을 처리하지 못했습니다."]],
  ["same_day_publication_ambiguous", ["정정 확인", "같은 날 접수된 공시 중 최종 공시를 확정하지 못했습니다."]],
  ["source_bundle_missing", ["조회 대기", "이 실행 기록에 처리할 공시 자료가 없습니다."]],
  ["unsupported_correction_family", ["정정 확인", "정정본의 연결 관계를 검증할 수 없는 유형입니다."]],
  ["unsupported_periodic_filing", ["공시 판별", "수집한 정기공시의 종류나 표기를 현재 규칙으로 판별하지 못했습니다."]],
  ["viewer_rate_limit", ["원문 접속", "DART 원문 화면의 접속 한도에 도달했습니다."]],
  ["viewer_transport_error", ["원문 접속", "DART 원문 화면을 불러오지 못했습니다."]],
  ["withdrawal_or_order_requires_review", ["공시 판별", "철회나 정정명령이 해당 공시에 미치는 영향을 확인해야 합니다."]],
]);
const reviewReasons = new Map([
  ...directReviewReasons,
  ["balance_group_unresolved", ["재무제표 확인", "요청한 범위의 재무상태표를 찾지 못했거나 어느 표인지 확정하지 못했습니다."]],
  ["cash_account_unresolved", ["계정 확인", "현금및현금성자산 행이 없거나 여러 행이 있어 하나로 확정하지 못했습니다."]],
  ["cash_amount_unit_unresolved", ["금액 확인", "금액이나 적용 단위를 읽지 못했습니다."]],
  ["cash_column_unresolved", ["기간·금액 확인", "요청한 기준일에 해당하는 금액 열을 읽지 못했습니다."]],
]);
const correctionReasonAliases = new Set([
  "correction_binding_unresolved", "correction_errata_observation_order", "correction_family_history_mismatch",
  "errata_location_required", "further_correction_unresolved", "quarterly_correction_unverified",
]);

// Mirror the compact exporter for older reports that store the original diagnostic code.
function reviewReasonCode(value: unknown, compact: boolean): string {
  if (typeof value !== "string") return "other";
  if (compact) return value;
  const code = value.split(":", 1)[0];
  if (directReviewReasons.has(code)) return code;
  if (value.includes("missing_or_ambiguous_balance_group")) return "balance_group_unresolved";
  if (value === "source_incomplete:기간 설명과 금액 열의 대응이 모호합니다") return "cash_column_unresolved";
  if (value.startsWith("source_incomplete:cash_column_unavailable:")) {
    if (value.endsWith("현금 행이 없거나 중복됩니다")) return "cash_account_unresolved";
    if (value.endsWith("현금 금액이나 적용 단위를 해석할 수 없습니다")) return "cash_amount_unit_unresolved";
    return "cash_column_unresolved";
  }
  return correctionReasonAliases.has(code) ? "correction_pair_evidence_required" : "other";
}

type CashAmount = { whole: bigint; fraction: string };
type CashMatchConditions = { minimum: CashAmount; anchor: string; earliest: string; scope: string };

function parseMoney(value: unknown, scale = 0): CashAmount {
  const parts = typeof value === "string" && /^(\d+)(?:\.(\d+))?(?:e([+-]?\d{1,3}))?$/i.exec(value);
  if (!parts || value.length > 48 || Math.abs(Number(parts[3] ?? 0)) > 24) throw Error("현금 금액 기록이 올바르지 않습니다.");
  const digits = parts[1] + (parts[2] ?? "");
  const point = parts[1].length + Number(parts[3] ?? 0) + scale - 8;
  const whole = point > 0 ? digits.padEnd(point, "0").slice(0, point) : "0";
  const fraction = ("0".repeat(Math.max(-point, 0)) + digits.slice(Math.max(point, 0))).replace(/0+$/, "");
  return { whole: BigInt(whole), fraction };
}
function formatMoney({ whole, fraction }: CashAmount): string {
  return whole.toLocaleString("ko-KR") + (fraction ? `.${fraction}` : "");
}
function belowMinimum(amount: CashAmount, minimum: CashAmount): boolean {
  // Fractions are normalized without trailing zeroes, so digit order is value order.
  return amount.whole < minimum.whole || (amount.whole === minimum.whole && amount.fraction < minimum.fraction);
}
function date(value: unknown): string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error("현금 기준일이 필요합니다.");
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp) || new Date(timestamp).toISOString().slice(0, 10) !== value) throw Error("현금 기준일이 올바르지 않습니다.");
  return value;
}
function earliestBalanceDate(anchor: string, months: number): string {
  const [year, month, day] = anchor.split("-").map(Number);
  const index = year * 12 + month - 1 - months;
  if (index < 12) throw Error("조회 허용 기간의 시작일이 올바르지 않습니다.");
  const firstYear = Math.floor(index / 12);
  const firstMonth = index % 12 + 1;
  const lastOfMonth = new Date(0);
  lastOfMonth.setUTCFullYear(firstYear, firstMonth, 0);
  const firstDay = Math.min(day, lastOfMonth.getUTCDate());
  return `${String(firstYear).padStart(4, "0")}-${String(firstMonth).padStart(2, "0")}-${String(firstDay).padStart(2, "0")}`;
}
function record(value: unknown): Record<string, unknown> {
  if (!isRecord(value)) throw Error("현금 결과 객체가 필요합니다.");
  return value;
}
function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function isReceipt(value: unknown): value is string {
  return typeof value === "string" && /^\d{14}$/.test(value);
}
function name(value: unknown): string {
  if (typeof value !== "string" || !value.trim() || value.length > 200) throw Error("법인명이 올바르지 않습니다.");
  return value;
}
function verifiedTable(value: unknown, receipt: string): URL | null {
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
  return url;
}
function amountLink(value: unknown, url: URL, amount: string): string | null {
  const highlight = record(value).amount_highlight;
  if (!highlight || typeof highlight !== "object" || Array.isArray(highlight)) return null;
  const { text, unit, url: target } = record(highlight);
  const scale = typeof unit === "string" ? wonUnitScale.get(unit) : undefined;
  if (scale === undefined || typeof text !== "string" || text.length > 48 ||
      !/^\d+(?:,\d{3})*(?:\.\d+)?$/.test(text)) return null;
  const expected = `${url.href}#:~:text=${encodeURIComponent(text)}`;
  return target === expected && formatMoney(parseMoney(text.replaceAll(",", ""), scale)) === amount ? expected : null;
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
function originalCashText(source: Record<string, unknown> | null, display: CashAmount): string | null {
  const { raw_amount: raw, unit: recordedUnit } = source ?? {};
  if ((raw === undefined || raw === null) && (recordedUnit === undefined || recordedUnit === null)) return null;
  const unit = typeof recordedUnit === "string" ? recordedUnit.trim() : "";
  const scale = wonUnitScale.get(unit);
  if (typeof raw !== "string" || scale === undefined) throw new CashReviewConditionError("sourceUnit");
  const text = raw.trim();
  if (text.length > 48 || !/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(text))
    throw new CashReviewConditionError("sourceUnit");
  const amount = parseMoney(text.replace(/^[+-]|,/g, ""), scale);
  const negative = text.startsWith("-") && (amount.whole !== 0n || amount.fraction !== "");
  if (negative || amount.whole !== display.whole || amount.fraction !== display.fraction)
    throw new CashReviewConditionError("sourceAmount");
  return `${text} ${unit}`;
}
function row(company: Record<string, unknown>, code: string, sample: boolean, compact: boolean,
    { minimum, anchor, earliest, scope }: CashMatchConditions): CashRow {
  const query = record(company.query_result);
  const found = record(query.selected_report);
  const { receipt } = found;
  const statement = found.source_statement;
  if (statement !== undefined && statement !== "cash_flow" && statement !== "balance_sheet") {
    throw Error("금액이 나온 재무제표 기록이 올바르지 않습니다.");
  }
  const basis = typeof found.basis === "string" ? bases.get(found.basis) : undefined;
  if (!isReceipt(receipt) || query.selected_receipt !== receipt ||
      found.corp_code !== code || query.status !== "document_match" || found.status !== "document_match" ||
      found.currency !== "KRW" || !basis) throw Error("충족 결과와 공시의 식별자가 일치해야 합니다.");
  const parsedAmount = parseMoney(found.amount_krw);
  const actualDate = date(found.actual_as_of);
  if (belowMinimum(parsedAmount, minimum)) throw new CashReviewConditionError("amount");
  if (actualDate > anchor) throw new CashReviewConditionError("date");
  if (actualDate < earliest) throw new CashReviewConditionError("age");
  const supportedBases = scope === "standalone" ? ["standalone", "separate", "individual"] : [scope];
  if (!supportedBases.some(item => item === found.basis)) throw new CashReviewConditionError("scope");
  const original = found.document_amount === undefined
    ? (typeof found.locator === "string" && !found.locator.startsWith("fnlttSinglAcntAll.json/") ? found : null)
    : record(found.document_amount);
  const raw = originalCashText(original, parsedAmount);
  const reference = typeof original?.unit === "string" && original.unit.trim() === "원" ? raw : null;
  const translation = issuerKrwTranslation(found.issuer_krw_translation, reference);
  const amount = formatMoney(parsedAmount);
  const table = translation ? null : verifiedTable(found.table_link, receipt);
  return {
    code, name: name(sample ? company.corp_name : company.current_name), amount,
    date: actualDate, basis, original: translation ? `${translation.originalAmount}엔` : raw,
    receipt, translation, cashFlow: statement === "cash_flow",
    evidenceUrl: table ? amountLink(found.table_link, table, amount) : null,
    tableUrl: compact ? table?.href ?? null : null,
  };
}

function archivedCandidateReceipts(query: unknown, code: string): string[] {
  if (!isRecord(query) || !Array.isArray(query.input_archives)) return [];
  const receipts = new Set<string>();
  for (const archive of query.input_archives as unknown[]) {
    if (isRecord(archive) && archive.corp_code === code && isReceipt(archive.receipt) &&
        archive.source_url === `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${archive.receipt}`) {
      receipts.add(archive.receipt);
    }
  }
  return [...receipts];
}

function pendingRow(company: Record<string, unknown>, code: string, status: PendingRow["status"], compact: boolean): PendingRow | null {
  const displayName = company.current_name ?? company.corp_name;
  if (!compact && typeof displayName !== "string") return null;
  const rawReason = compact ? company.review_reason : company.reason;
  const [stage, reason] = reviewReasons.get(reviewReasonCode(rawReason, compact)) ??
    ["상세 미기록", "이 기록만으로 구체적인 이유를 확인할 수 없습니다."];
  const receipts: unknown = compact ? company.candidate_receipts : archivedCandidateReceipts(company.query_result, code);
  if (!Array.isArray(receipts) || !receipts.every(isReceipt) ||
      new Set(receipts).size !== receipts.length || (compact && Object.hasOwn(company, "query_result")))
    throw Error("보류 법인의 원문 후보 기록이 올바르지 않습니다.");
  return { code, name: name(displayName), status, stage, reason, candidateReceipts: receipts };
}

function queryConditions(data: Record<string, unknown>, sample: boolean) {
  const scope = sample ? data.basis : data.scope;
  const mode = sample ? "latest" : data.mode;
  const months = data.max_age_months;
  if (typeof scope !== "string" || (mode !== "latest" && mode !== "as_of") || typeof months !== "number" ||
      !Number.isSafeInteger(months) || months < 0) throw Error("현금 조회 조건이 올바르지 않습니다.");
  const basis = bases.get(scope);
  if (!basis) throw Error("현금 조회 조건이 올바르지 않습니다.");
  const minimum = parseMoney(data.minimum_krw);
  const anchor = date(sample && typeof data.query_executed_at === "string"
    ? new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date(data.query_executed_at))
    : data.requested_as_of);
  const earliest = earliestBalanceDate(anchor, months);
  const conditions: Conditions = [
    { label: "조회 조건", value: `현금및현금성자산 ${formatMoney(minimum)}억 원 이상`, field: "minimum_krw" },
    { label: "자료 시점", value: mode === "latest" ? "법인별 최신 자료" : "지정한 기준일", field: "mode" },
    { label: "기준 날짜", value: anchor, field: mode === "as_of" ? "as_of" : undefined },
    { label: "이전 자료 허용", value: months ? `${months.toLocaleString("ko-KR")}개월` : "정확히 일치", field: "max_age_months" },
    { label: "재무 범위", value: basis, field: "scope" },
  ];
  if (sample) conditions.push({ label: "조회 대상", value: `공개 표본 ${Array.isArray(data.companies) ? data.companies.length : 0}곳`, field: undefined });
  else conditions.push({ label: "조회 대상", value: "실행일 현재 상장법인", field: "universe" });
  return { conditions, match: { minimum, anchor, earliest, scope } };
}

export function parseCashReview(input: unknown): CashReview | null {
  if (!input || typeof input !== "object" || Array.isArray(input)) return null;
  const root = record(input);
  const sample = root.scope === "explicit_live_sample_not_market_universe";
  const survey = root.run_scope === "current_opendart_universe_with_bounded_source_collection";
  const compact = root.schema === CASH_REVIEW_SCHEMA;
  if (compact && (!survey || sample)) throw Error("지원하지 않는 현금 요약 범위입니다.");
  if (!sample && !survey) return null;
  const data = sample ? root : record(root.survey);
  const total = sample && Array.isArray(root.stocks) ? root.stocks.length : data.target_count;
  if (!Array.isArray(data.companies) || !data.companies.length || data.companies.length !== total ||
      (!sample && (data.query_type !== "cash" || data.run_scope !== "provided_universe_and_captured_reports")))
    throw Error("보고서 대상 수와 법인 목록이 일치해야 합니다.");
  const { conditions, match } = queryConditions(data, sample);
  const observed = { document_match: 0, document_non_match: 0, needs_review: 0, not_processed: 0 };
  const seen = new Set<string>();
  const rows: CashRow[] = [];
  const pending: PendingRow[] = [];
  for (const value of data.companies) {
    const company = record(value);
    const code = company.corp_code;
    const status = statuses.find(item => item === company.status);
    if (typeof code !== "string" || !/^\d{8}$/.test(code) || seen.has(code) || !status) throw Error("법인 상태를 중복 없이 구분해야 합니다.");
    seen.add(code);
    observed[status]++;
    if (status === "document_match") rows.push(row(company, code, sample, compact, match));
    if (status === "needs_review" || status === "not_processed") {
      const item = pendingRow(company, code, status, compact);
      if (item) pending.push(item);
    }
  }
  const counts = record(data.counts);
  if (statuses.some(status => (sample ? counts[status] ?? 0 : counts[status]) !== observed[status]))
    throw Error("법인 상태 집계와 결과 행이 일치해야 합니다.");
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
  return { conditions, counts: observed, total: data.companies.length, rows, pending, sample, stopped: typeof root.stop_reason === "string" };
}
