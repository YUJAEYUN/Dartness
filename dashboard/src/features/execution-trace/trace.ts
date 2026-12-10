import { CASH_REVIEW_SCHEMA, parseCashReview, type CashReview } from "./cash-review";

/** Read stored observations only. Input order is not a causal dependency graph. */
export const MAX_BYTES = 2 * 1024 * 1024;
export const MAX_WORKBOOK_BYTES = 32 * 1024 * 1024;
export type WorkbookEvidence = { bytes: number; sha256: string };
type ReviewFiles = {
  source: WorkbookEvidence; workbook: WorkbookEvidence; binding: "same_output" | "matching_rows";
};
export type Step = {
  id: string; title: string; state: "running" | "completed" | "failed" | "unknown";
  started: string | null; ended: string | null; actor: string;
  details: string[]; responseDetails?: string[]; sourceOrdinal: number; receipt?: string;
};
export type Trace = {
  source: "DART 도구 기록" | "Codex CLI 저장 이벤트" | "Claude Code 저장 훅";
  steps: Step[]; ignored: number; notes: string[]; workbook?: WorkbookEvidence;
};
function obj(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error("기록 객체가 필요합니다.");
  return value as Record<string, unknown>;
}
function instant(value: unknown): string | null {
  if (value === undefined || value === null) return null;
  if (typeof value !== "string") throw Error("시간대가 있는 시각이 필요합니다.");
  const parts = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,9})?(Z|[+-]\d{2}:\d{2})$/.exec(value);
  if (!parts || !Number.isFinite(Date.parse(value))) throw Error("시간대가 있는 시각이 필요합니다.");
  const [, year, month, day, hour, minute, second] = parts;
  const y = Number(year), m = Number(month), d = Number(day);
  const leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  if (y < 1 || m < 1 || m > 12 || d < 1 || d > days[m - 1] || Number(hour) > 23 || Number(minute) > 59 || Number(second) > 59) throw Error("올바른 달력 시각이 필요합니다.");
  return value;
}
function integer(value: unknown): value is number {
  return Number.isSafeInteger(value);
}
function workbookEvidence(value: unknown): WorkbookEvidence {
  const { bytes, sha256 } = obj(value);
  if (!integer(bytes) || bytes <= 0 || typeof sha256 !== "string" || !/^[a-f0-9]{64}$/.test(sha256))
    throw Error("엑셀 크기와 SHA-256이 필요합니다.");
  return { bytes, sha256 };
}
export async function matchesWorkbook(file: Blob, expected: WorkbookEvidence): Promise<boolean> {
  if (file.size > MAX_WORKBOOK_BYTES || file.size !== expected.bytes) return false;
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("") === expected.sha256;
}
function identifier(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0 && value.length <= 256;
}
const endpoints: Record<string, string> = { "corpCode.xml": "법인 코드 목록 받기", "company.json": "법인 기본정보 조회", "list.json": "공시 목록 조회", "document.xml": "공시 원문 받기", "fnlttSinglAcntAll.json": "현금 재무 API 조회" };
function dart(records: unknown[]): Trace {
  const steps = records.map((value, index): Step => {
    const r = obj(value);
    const title = typeof r.endpoint === "string" && Object.hasOwn(endpoints, r.endpoint) ? endpoints[r.endpoint] : typeof r.url === "string" && /^https:\/\/dart\.fss\.or\.kr\//.test(r.url) ? "DART 뷰어" : "기타 요청";
    const started = instant(r.started_at), ended = instant(r.finished_at);
    if (started && ended && Date.parse(ended) < Date.parse(started)) throw Error("종료 시각이 시작보다 빠릅니다.");
    const hasResponse = typeof r.sha256 === "string" && /^[a-f0-9]{64}$/.test(r.sha256) && integer(r.bytes) && r.bytes >= 0;
    const state = r.failure !== undefined ? "failed" : hasResponse && ended ? "completed" : ended ? "unknown" : started ? "running" : "unknown";
    const responseDetails = [`응답 해시: ${hasResponse ? r.sha256 : "미기록"}`, `응답 크기: ${integer(r.bytes) && r.bytes >= 0 ? `${r.bytes}바이트` : "미기록"}`];
    const details: string[] = [];
    if (started && ended) details.push(`소요시간: ${((Date.parse(ended) - Date.parse(started)) / 1000).toFixed(3)}초`);
    let receipt: string | undefined;
    if (r.parameters !== undefined) {
      const p = obj(r.parameters);
      for (const [key, pattern] of Object.entries({ corp_code: /^\d{8}$/, bsns_year: /^20\d{2}$/, reprt_code: /^1101[1-4]$/, fs_div: /^(OFS|CFS)$/, rcept_no: /^\d{14}$/ })) {
        const item = p[key];
        if (typeof item === "string" && pattern.test(item)) {
          const names: Record<string, string> = { corp_code: "법인 코드", bsns_year: "사업연도", reprt_code: "보고서 코드", fs_div: "재무 범위 요청", rcept_no: "공시 접수번호" };
          details.push(`${names[key]}: ${item}`);
          if (r.endpoint === "document.xml" && key === "rcept_no") receipt = item;
        }
      }
    }
    return { id: `s${index}`, title, state, started, ended, actor: "조회 도구", details, responseDetails, sourceOrdinal: index + 1, receipt };
  });
  return { source: "DART 도구 기록", steps, ignored: 0, notes: ["요청 순서는 실행 기록의 배열 순서입니다. 병렬 요청의 선후·인과관계를 뜻하지 않습니다.", "응답 수신 완료는 조회 결과의 정확성 검증 통과와 다릅니다."] };
}
const codexKinds: Record<string, string> = { command_execution: "명령 실행", mcp_tool_call: "MCP 도구", web_search: "웹 검색", file_change: "파일 변경", agent_message: "에이전트 메시지" };
function native(records: unknown[]): Trace {
  const steps: Step[] = [];
  const active = new Map<string, number>();
  let source: Trace["source"] | null = null, ignored = 0, thread = "initial", turn = 0;
  for (const [index, value] of records.entries()) {
    const r = obj(value);
    const mode = typeof r.hook_event_name === "string" ? "Claude Code 저장 훅" : typeof r.type === "string" ? "Codex CLI 저장 이벤트" : null;
    if (!mode || (source && source !== mode)) throw Error("지원 형식 하나의 기록만 가져올 수 있습니다.");
    source = mode;
    let title: string | undefined, key = "", state: Step["state"] = "unknown", details: string[] = [];
    if (mode === "Codex CLI 저장 이벤트") {
      if (r.type === "thread.started") { if (!identifier(r.thread_id)) throw Error("스레드 식별자가 없습니다."); thread = r.thread_id; turn = 0; }
      if (r.type === "turn.started") turn++;
      if (r.type === "turn.failed" || r.type === "error") { title = "런타임 오류"; state = "failed"; }
      if (["item.started", "item.updated", "item.completed"].includes(String(r.type))) {
        const item = obj(r.item);
        if (!identifier(item.id) || typeof item.type !== "string") throw Error("항목 식별자와 종류가 필요합니다.");
        title = Object.hasOwn(codexKinds, item.type) ? codexKinds[item.type] : undefined; key = JSON.stringify([thread, turn, item.id]);
        state = r.type !== "item.completed" ? "running" : item.status === "failed" || (integer(item.exit_code) && item.exit_code !== 0) ? "failed" : item.status === "in_progress" ? "unknown" : "completed";
        if (integer(item.exit_code)) details.push(`종료 코드: ${item.exit_code}`);
      }
    } else {
      if (!identifier(r.session_id) || (r.agent_id !== undefined && !identifier(r.agent_id))) throw Error("훅 세션·에이전트 식별자가 올바르지 않습니다.");
      const event = r.hook_event_name;
      const tools: Record<string, string> = { Bash: "명령 실행", Read: "파일 읽기", Edit: "파일 수정", Write: "파일 작성", WebSearch: "웹 검색", WebFetch: "웹 문서 읽기", Agent: "서브에이전트 호출", Task: "서브에이전트 호출" };
      if (["PreToolUse", "PostToolUse", "PostToolUseFailure"].includes(String(event))) {
        if (!identifier(r.tool_use_id) || typeof r.tool_name !== "string") throw Error("도구 호출 식별자가 없습니다.");
        title = Object.hasOwn(tools, r.tool_name) ? tools[r.tool_name] : "기타 도구";
        key = JSON.stringify(["tool", r.session_id, r.agent_id ?? null, r.tool_use_id]);
        state = event === "PreToolUse" ? "running" : event === "PostToolUseFailure" ? "failed" : "completed";
      } else if (event === "SubagentStart" || event === "SubagentStop") {
        if (!identifier(r.agent_id)) throw Error("서브에이전트 식별자가 없습니다.");
        title = "서브에이전트 수명주기"; key = JSON.stringify(["agent", r.session_id, r.agent_id]);
        state = event === "SubagentStart" ? "running" : "completed";
      }
    }
    if (!title) { ignored++; continue; }
    const existing = key ? active.get(key) : undefined;
    const entry: Step = { id: `s${steps.length}`, title, state, started: null, ended: null, actor: mode === "Claude Code 저장 훅" && r.agent_id ? "서브에이전트 관련 기록" : "런타임 기록", details, sourceOrdinal: index + 1 };
    if (existing !== undefined) {
      const previous = steps[existing];
      if (previous.state !== "running") throw Error("종료된 호출의 중복 기록입니다.");
      steps[existing] = { ...previous, state, details, sourceOrdinal: index + 1 };
    } else { if (key) active.set(key, steps.length); steps.push(entry); }
  }
  if (!source || steps.length === 0) throw Error("표시할 지원 이벤트가 없습니다.");
  return { source, steps, ignored, notes: ["저장 이벤트의 관측 순서입니다. 부모 관계·의존성·분기 이유는 추론하지 않습니다.", "이 가져오기는 런타임 실행·기록 출처를 인증하지 않습니다. 실제 Cloud·Claude 자동 수집은 미연결입니다.", "기본 이벤트에 없는 시각은 만들지 않습니다. 명령·원시 출력·프롬프트·추론 내용은 표시하지 않습니다."] };
}
export function parseStoredExecution(text: string): { trace: Trace | null; review: CashReview | null; reviewFiles?: ReviewFiles } {
  if (new TextEncoder().encode(text).byteLength > MAX_BYTES) throw Error("2MiB 이하의 기록을 선택하세요.");
  const trimmed = text.trim();
  if (!trimmed) throw Error("빈 기록입니다.");
  let parsed: unknown;
  try { parsed = JSON.parse(trimmed); } catch { parsed = undefined; }
  if (parsed !== undefined) {
    const root = obj(parsed);
    const review = parseCashReview(root);
    if (root.schema === CASH_REVIEW_SCHEMA) {
      const binding = root.workbook_binding;
      if (!review || Object.hasOwn(root, "requests") || (binding !== "same_output" && binding !== "matching_rows"))
        throw Error("요약 기록과 엑셀의 확인 정보가 필요합니다.");
      const source = workbookEvidence(root.source_report);
      const workbook = workbookEvidence(root.workbook);
      if (workbook.bytes > MAX_WORKBOOK_BYTES) throw Error("엑셀 대조 한도를 넘었습니다.");
      return { trace: null, review, reviewFiles: { source, workbook, binding } };
    }
    if (typeof root.schema === "string" && root.schema.startsWith("cash-run-review-"))
      throw Error("지원하지 않는 현금 요약 버전입니다.");
    if (Array.isArray(root.requests)) {
      if (root.requests.length === 0 || root.requests.length > 500) throw Error("요청 1~500개가 필요합니다.");
      const trace = dart(root.requests);
      if (root.workbook !== undefined) trace.workbook = workbookEvidence(root.workbook);
      return { trace, review };
    }
    return { trace: review && !Object.hasOwn(root, "requests") ? null : native([root]), review };
  }
  const lines = trimmed.split(/\r?\n/).filter(line => line.trim());
  if (lines.length > 2000) throw Error("이벤트는 최대 2000줄입니다.");
  const result = native(lines.map(line => JSON.parse(line) as unknown));
  if (result.steps.length > 500) throw Error("단계는 최대 500개입니다.");
  return { trace: result, review: null };
}
export function visibleSteps(steps: Step[], selected: number, limit = 16): Step[] {
  const start = Math.max(0, Math.min(selected - Math.floor(limit * 0.375), steps.length - limit));
  return steps.slice(start, start + limit);
}
