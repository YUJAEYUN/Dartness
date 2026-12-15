import { belowMinimum, formatMoney, matchesYenConversion, parseMoney, sameAmount, type CashAmount } from "./cash-amount";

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
  period: "법인별로 기록한 조회 기간이 전체 조회 조건과 달라요.",
  failure: "공시 금액을 확인하지 못한 법인이 충족 결과에 포함돼 있어요.",
  minimum: "보고서에 기록된 최소 금액이 조회 조건과 달라요.",
  currency: "요청한 통화와 보고서의 원화 금액이 일치하지 않아요.",
  amount: "조건 충족으로 기록된 금액이 조회 기준보다 낮아요.",
  date: "조건 충족으로 기록된 잔액 기준일이 조회 기준일보다 늦어요.",
  age: "조건 충족으로 기록된 잔액 기준일이 조회 허용 기간보다 이전이에요.",
  scope: "조건 충족으로 기록된 재무 범위가 조회 조건과 달라요.",
  sourceAmount: "원문 금액과 단위를 환산한 값이 표시 금액과 달라요.",
  sourceUnit: "기록한 원문 금액과 단위를 확인할 수 없어요.",
  translation: "공시 원화 환산 근거가 올바르지 않습니다.",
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
  ["cash_statement_amount_mismatch", ["금액 확인", "재무상태표와 현금흐름표의 기말 현금및현금성자산 금액이 다릅니다."]],
  ["document_viewer_amount_mismatch", ["금액 확인", "공시 원문과 DART 화면의 현금 금액이 다릅니다."]],
  ["api_viewer_amount_mismatch", ["금액 확인", "재무 API와 DART 화면의 현금 금액이 다릅니다."]],
  ["basis_scope_mismatch", ["재무제표 확인", "요청한 재무 범위와 준비한 자료가 다릅니다."]],
  ["company_limit_reached", ["조회 대기", "이번 실행에서 처리할 법인 수 한도에 도달했습니다."]],
  ["company_not_found_in_registry", ["법인 찾기", "DART 명부에서 해당 종목코드의 법인을 찾지 못했습니다."]],
  ["correction_pair_evidence_required", ["정정 확인", "원본과 정정본을 연결할 공식 근거가 부족합니다."]],
  ["issuer_reference_unverified", ["금액 확인", "같은 공시의 원화 환산 근거를 확인하지 못했습니다."]],
  ["missing_file", ["원문 수집", "DART에서 공시 원문 파일을 찾지 못했습니다."]],
  ["network_error", ["자료 수집", "DART와 통신하는 중 오류가 발생했습니다."]],
  ["no_data", ["자료 수집", "DART에서 요청한 공시 자료를 찾지 못했습니다."]],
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
  ["cash_source_conflict", ["원문 확인", "공시 표에서 기간, 재무 범위 또는 단위 표시가 서로 맞지 않습니다."]],
  ["cash_column_unresolved", ["기간·금액 확인", "요청한 기준일에 해당하는 금액 열을 읽지 못했습니다."]],
]);
const correctionReasonAliases = new Set([
  "correction_binding_unresolved", "correction_errata_observation_order", "correction_family_history_mismatch",
  "errata_location_required", "further_correction_unresolved", "quarterly_correction_unverified",
]);

// Mirror the compact exporter for older reports that store the original diagnostic code.
function legacyReviewReason(value: unknown): string {
  if (typeof value !== "string") return "other";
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

type CashMatchConditions = { mode: string; minimum: CashAmount; anchor: string; earliest: string; scope: string };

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
// Only unsigned text can be highlighted. A source cell may have a leading sign.
const unsignedStatementNumber = /^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/;

function amountLink(value: unknown, url: URL, amount: CashAmount): string | null {
  const highlight = record(value).amount_highlight;
  if (!highlight || typeof highlight !== "object" || Array.isArray(highlight)) return null;
  const { text, unit, url: target } = record(highlight);
  const scale = typeof unit === "string" ? wonUnitScale.get(unit) : undefined;
  if (scale === undefined || typeof text !== "string" || text.length > 48 ||
      !unsignedStatementNumber.test(text)) return null;
  const expected = `${url.href}#:~:text=${encodeURIComponent(text)}`;
  return target === expected && sameAmount(parseMoney(text.replaceAll(",", ""), scale), amount) ? expected : null;
}

function matchesClosingPeriod(value: string, actualDate: string): boolean {
  const month = actualDate.slice(0, 7).replace("-", ".");
  const nextDay = new Date(actualDate);
  nextDay.setUTCDate(nextDay.getUTCDate() + 1);
  if (nextDay.getUTCDate() !== 1) return false;
  return value.split(" / ").every(period => {
    const range = /^(\d{4}\.(?:0[1-9]|1[0-2]))~(\d{4}\.(?:0[1-9]|1[0-2]))$/.exec(period);
    return range && range[1] <= range[2] && range[2] === month;
  });
}

function issuerKrwTranslation(value: unknown, referenceAmount: string | null,
    display: CashAmount, actualDate: string): IssuerKrwTranslation | null {
  if (value === undefined) return null;
  const proof = record(value);
  const { original_amount: originalAmount, closing_rate_krw_per_jpy: closingRate,
    rate_period: ratePeriod, rate_source: rateSource } = proof;
  if (!referenceAmount || proof.original_unit !== "JPY" || proof.reference_unit !== "KRW" ||
      typeof originalAmount !== "string" || originalAmount.length > 64 ||
      !/^\+?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.0+)?$/.test(originalAmount) ||
      typeof closingRate !== "string" || closingRate.length > 32 ||
      !/^\d+(?:\.\d+)?(?:e[+-]?\d{1,2})?$/i.test(closingRate) ||
      typeof ratePeriod !== "string" || ratePeriod.length > 200 ||
      !matchesClosingPeriod(ratePeriod, actualDate) ||
      !matchesYenConversion(originalAmount, closingRate, display) ||
      typeof rateSource !== "string" || !rateSource.trim() || rateSource.length > 200) {
    throw new CashReviewConditionError("translation");
  }
  return { originalAmount, referenceAmount, closingRate, ratePeriod, rateSource };
}
function checkedAmount(source: Record<string, unknown>, display: CashAmount) {
  const { raw_amount: raw, unit: recordedUnit } = source;
  const unit = typeof recordedUnit === "string" ? recordedUnit.trim() : "";
  const scale = wonUnitScale.get(unit);
  if (typeof raw !== "string" || scale === undefined) throw new CashReviewConditionError("sourceUnit");
  const text = raw.trim();
  if (text.length > 48 || !unsignedStatementNumber.test(text.replace(/^[+-]/, "")))
    throw new CashReviewConditionError("sourceUnit");
  const amount = parseMoney(text.replace(/^[+-]|,/g, ""), scale);
  const negative = text.startsWith("-") && (amount.whole !== 0n || amount.fraction !== "");
  if (negative || !sameAmount(amount, display))
    throw new CashReviewConditionError("sourceAmount");
  return { text: `${text} ${unit}`, unit };
}

function documentAmount(found: Record<string, unknown>, display: CashAmount) {
  // The locator identifies the source for display. Every recorded amount must agree independently.
  const reported = found.raw_amount == null && found.unit == null ? null : checkedAmount(found, display);
  if (found.document_amount !== undefined) {
    const document = record(found.document_amount);
    if (document.amount_krw !== undefined && !sameAmount(parseMoney(document.amount_krw), display)) {
      throw new CashReviewConditionError("sourceAmount");
    }
    return checkedAmount(document, display);
  }
  if (typeof found.locator !== "string" || found.locator.startsWith("fnlttSinglAcntAll.json/")) return null;
  return reported;
}

// Compact and historical reports omit some fields. Check every retained copy.
function checkSavedConditions(query: Record<string, unknown>, found: Record<string, unknown>,
    actual: string, { mode, minimum, anchor, earliest }: CashMatchConditions) {
  for (const saved of [query.minimum_krw, found.minimum_krw]) {
    if (saved !== undefined && !sameAmount(parseMoney(saved), minimum))
      throw new CashReviewConditionError("minimum");
  }
  if (found.requested_currency !== undefined && found.requested_currency !== "KRW")
    throw new CashReviewConditionError("currency");
  if (found.failure != null) throw new CashReviewConditionError("failure");
  if (query.basis !== undefined && query.basis !== found.basis)
    throw new CashReviewConditionError("scope");
  if ((query.requested_as_of !== undefined && query.requested_as_of !== anchor) ||
      (found.requested_as_of !== undefined && found.requested_as_of !== anchor) ||
      (query.earliest_date !== undefined && query.earliest_date !== earliest) ||
      (found.request_mode !== undefined && found.request_mode !== mode) ||
      (found.is_prior !== undefined && found.is_prior !== (actual < anchor)))
    throw new CashReviewConditionError("period");
}

function checkStatementSources(report: Record<string, unknown>, balance: Record<string, unknown>,
    flow: Record<string, unknown>, compact: boolean) {
  // An API row carries the original balance sheet amount separately, in its own display unit.
  const native = report.document_amount ?? report;
  const digest = balance.document_sha256;
  if (!isRecord(native) || typeof digest !== "string" || !/^[0-9a-f]{64}$/.test(digest) ||
      flow.document_sha256 !== digest ||
      (report.document_sha256 !== undefined && report.document_sha256 !== digest) ||
      (native.document_sha256 !== undefined && native.document_sha256 !== digest))
    throw new CashReviewConditionError("failure");
  const shortened = compact && native === report && native.locator === "document";
  if (typeof balance.locator !== "string" || !balance.locator.trim() ||
      typeof flow.locator !== "string" || !flow.locator.trim() ||
      balance.locator.trim() === flow.locator.trim() ||
      (!shortened && native.locator !== undefined && native.locator !== balance.locator))
    throw new CashReviewConditionError("failure");
  if (balance.unit !== flow.unit || balance.unit !== native.unit)
    throw new CashReviewConditionError("sourceUnit");
  if (balance.raw_amount !== native.raw_amount)
    throw new CashReviewConditionError("sourceAmount");
}

// A disagreement cannot be counted as either a match or a non-match.
function checkStatementComparison(query: unknown, compact: boolean) {
  const report = isRecord(query) ? query.selected_report : undefined;
  if (!isRecord(report) || report.statement_comparison === undefined) return;
  const proof = report.statement_comparison;
  if (!isRecord(proof)) throw new CashReviewConditionError("failure");
  if (proof.status === "not_compared") {
    if (typeof proof.reason !== "string" || !proof.reason.trim() ||
        Object.keys(proof).some(key => key !== "status" && key !== "reason"))
      throw new CashReviewConditionError("failure");
    return;
  }
  if (proof.status !== "matched" || typeof proof.difference_krw !== "string" ||
      !sameAmount(parseMoney(proof.difference_krw), { whole: 0n, fraction: "" }))
    throw new CashReviewConditionError("failure");
  const display = parseMoney(report.amount_krw);
  const balance = proof.balance_sheet;
  const flow = proof.cash_flow;
  if (!isRecord(balance) || !isRecord(flow)) throw new CashReviewConditionError("failure");
  checkStatementSources(report, balance, flow, compact);
  for (const source of [balance, flow]) {
    if (source.as_of !== report.actual_as_of) throw new CashReviewConditionError("period");
    if (!sameAmount(parseMoney(source.amount_krw), display))
      throw new CashReviewConditionError("sourceAmount");
    checkedAmount(source, display);
  }
}

function checkConflicts(company: Record<string, unknown>, query: Record<string, unknown>,
    found: Record<string, unknown>) {
  const api = query.financial_api;
  const link = found.table_link;
  if (company.reason != null || company.review_reason != null || query.reason != null ||
      found.viewer_conflict != null ||
      (isRecord(link) && (link.failure === "api_viewer_amount_mismatch" ||
        link.failure === "document_viewer_amount_mismatch")) ||
      (isRecord(api) && (api.path === "needs_review" || api.review_reason != null ||
        api.difference_krw != null || api.conflicting_amounts_krw != null ||
        api.document_amount_check === "mismatch")))
    throw new CashReviewConditionError("failure");
}

function row(company: Record<string, unknown>, code: string, sample: boolean, compact: boolean,
    conditions: CashMatchConditions): CashRow {
  const { minimum, anchor, earliest, scope } = conditions;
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
  checkConflicts(company, query, found);
  checkSavedConditions(query, found, actualDate, conditions);
  if (belowMinimum(parsedAmount, minimum)) throw new CashReviewConditionError("amount");
  if (actualDate > anchor) throw new CashReviewConditionError("date");
  if (actualDate < earliest) throw new CashReviewConditionError("age");
  const supportedBases = scope === "standalone" ? ["standalone", "separate", "individual"] : [scope];
  if (!supportedBases.some(item => item === found.basis)) throw new CashReviewConditionError("scope");
  const original = documentAmount(found, parsedAmount);
  const reference = statement !== "cash_flow" && original?.unit === "원" ? original.text : null;
  const translation = issuerKrwTranslation(found.issuer_krw_translation, reference, parsedAmount, actualDate);
  const table = translation ? null : verifiedTable(found.table_link, receipt);
  return {
    code, name: name(sample ? company.corp_name : company.current_name), amount: formatMoney(parsedAmount),
    date: actualDate, basis, original: translation ? `${translation.originalAmount}엔` : original?.text ?? null,
    receipt, translation, cashFlow: statement === "cash_flow",
    evidenceUrl: table ? amountLink(found.table_link, table, parsedAmount) : null,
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

function pendingRow(company: Record<string, unknown>, code: string, status: PendingRow["status"], compact: boolean): PendingRow {
  const reasonCode = compact || Object.hasOwn(company, "review_reason")
    ? company.review_reason : legacyReviewReason(company.reason);
  const [stage, reason] = reviewReasons.get(typeof reasonCode === "string" ? reasonCode : "other") ??
    ["상세 미기록", "이 기록만으로 구체적인 이유를 확인할 수 없습니다."];
  if (company.corp_code === undefined) {
    return { code, name: `종목코드 ${code}`, status, stage, reason, candidateReceipts: [] };
  }
  const receipts: unknown = compact ? company.candidate_receipts : archivedCandidateReceipts(company.query_result, code);
  if (!Array.isArray(receipts) || !receipts.every(isReceipt) ||
      new Set(receipts).size !== receipts.length || (compact && Object.hasOwn(company, "query_result")))
    throw Error("보류 법인의 원문 후보 기록이 올바르지 않습니다.");
  const displayName = company.current_name ?? company.corp_name;
  const label = !compact && displayName == null ? `법인코드 ${code}` : name(displayName);
  return { code, name: label, status, stage, reason, candidateReceipts: receipts };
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
  return { conditions, match: { mode, minimum, anchor, earliest, scope } };
}

function checkRunConditions(root: Record<string, unknown>, match: CashMatchConditions, months: unknown) {
  const { mode, anchor, earliest, minimum, scope } = match;
  if (root.assembly !== undefined) {
    const saved = record(root.assembly);
    if (!sameAmount(parseMoney(saved.minimum_krw), minimum)) throw new CashReviewConditionError("minimum");
    if (saved.scope !== scope) throw new CashReviewConditionError("scope");
    if (mode !== "latest" || saved.execution_date !== anchor || saved.max_age_months !== months)
      throw new CashReviewConditionError("period");
  }
  if (isRecord(root.intake) && root.intake.confirmed_dates !== undefined) {
    const dates = record(root.intake.confirmed_dates);
    if (dates.anchor_date !== anchor || dates.earliest_date !== earliest ||
        (mode === "latest" && dates.execution_date !== anchor))
      throw new CashReviewConditionError("period");
  }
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
  checkRunConditions(root, match, data.max_age_months);
  const observed = { document_match: 0, document_non_match: 0, needs_review: 0, not_processed: 0 };
  const seen = new Set<string>();
  const remainingStocks = sample && Array.isArray(root.stocks) ? new Set<unknown>(root.stocks) : null;
  const rows: CashRow[] = [];
  const pending: PendingRow[] = [];
  for (const value of data.companies) {
    const company = record(value);
    const status = statuses.find(item => item === company.status);
    const stock = company.stock_code;
    if (remainingStocks && stock !== undefined &&
        (typeof stock !== "string" || !/^\d{6}$/.test(stock) || !remainingStocks.delete(stock)))
      throw Error("표본에 요청한 종목코드가 중복되거나 일치하지 않습니다.");
    // A missing registry entry leaves only the requested stock code on a failed public sample.
    const stockOnly = remainingStocks && status === "needs_review" && company.corp_code === undefined;
    const code = stockOnly ? stock : company.corp_code;
    if (typeof code !== "string" || (!stockOnly && !/^\d{8}$/.test(code)) || seen.has(code) || !status)
      throw Error("법인 상태를 중복 없이 구분해야 합니다.");
    seen.add(code);
    observed[status]++;
    if (status === "document_match" || status === "document_non_match")
      checkStatementComparison(company.query_result, compact);
    if (status === "document_match") rows.push(row(company, code, sample, compact, match));
    if (status === "needs_review" || status === "not_processed") {
      pending.push(pendingRow(company, code, status, compact));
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
      const agrees = item.field === "minimum_krw"
        ? sameAmount(parseMoney(condition.value), match.minimum)
        : condition.value === expected[item.field as keyof typeof expected];
      if (!origin || !agrees) throw Error("조건 출처와 실행 조건이 일치해야 합니다.");
      item.origin = origin;
    }
  }
  return { conditions, counts: observed, total: data.companies.length, rows, pending, sample, stopped: typeof root.stop_reason === "string" };
}
