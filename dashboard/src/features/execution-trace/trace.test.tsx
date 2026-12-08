import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { parseStoredExecution, visibleSteps, matchesWorkbook, MAX_BYTES } from "./trace";
import { ExecutionTrace } from "./ExecutionTrace";
import sample from "./sample.json";
const stream = (...rows: unknown[]) => rows.map(row => JSON.stringify(row)).join("\n");
const event = (type: string, item: object) => ({ type, item });
const command = { id: "item_1", type: "command_execution", command: "SECRET", aggregated_output: "PRIVATE", status: "completed", exit_code: 0 };
function parseTrace(text: string) {
  const { trace } = parseStoredExecution(text);
  if (!trace) throw Error("실행 요청 기록이 필요합니다.");
  return trace;
}
describe("저장 실행 관측", () => {
  it("실제 저장15요청을 순서·시간과 읽으며 금융 성공으로 인증하지 않는다", () => {
    const result = parseTrace(JSON.stringify(sample));
    expect(result.steps).toHaveLength(15);
    expect(result.steps.filter(s => s.title === "현금 재무 API 조회")).toHaveLength(2);
    expect(result.steps.every(s => s.state === "completed")).toBe(true);
    expect(result.steps[0].details).toContain("소요시간: 231.671초");
    expect(result.steps[0].responseDetails).toContain("응답 크기: 3641627바이트");
    expect(result.notes.join()).toContain("정확성 검증 통과와 다릅니다");
  });
  it("중단·실패를 완료로 만들지 않는다", () => {
    const result = parseTrace(JSON.stringify({ requests: [{ started_at: "2026-12-03T00:00:00Z" }, { failure: "PRIVATE", finished_at: "2026-12-03T00:01:00Z" }] }));
    expect(result.steps.map(s => s.state)).toEqual(["running", "failed"]);
    expect(JSON.stringify(result)).not.toContain("PRIVATE");
  });
  it("Codex 시작과 종료를 한 호출로 합치고 명령·출력·추론은 제외한다", () => {
    const result = parseTrace(stream({ type: "thread.started", thread_id: "t1" }, { type: "turn.started" }, event("item.started", command), event("item.completed", command), event("item.completed", { id: "r1", type: "reasoning", text: "INTERNAL" })));
    expect(result.steps).toHaveLength(1);
    expect(result.steps[0].state).toBe("completed");
    expect(result.steps[0].started).toBeNull();
    for (const secret of ["SECRET", "PRIVATE", "INTERNAL"]) expect(JSON.stringify(result)).not.toContain(secret);
    expect(result.ignored).toBe(3);
  });
  it("다른 스레드의 같은 호출 ID를 합치지 않는다", () => {
    const result = parseTrace(stream({ type: "thread.started", thread_id: "a" }, event("item.completed", command), { type: "thread.started", thread_id: "b" }, event("item.completed", command)));
    expect(result.steps).toHaveLength(2);
  });
  it("종료 코드와 런타임 실패를 보존한다", () => {
    const result = parseTrace(stream(event("item.completed", { ...command, exit_code: 1 }), { type: "turn.failed", error: { message: "PRIVATE" } }));
    expect(result.steps.map(s => s.state)).toEqual(["failed", "failed"]);
    expect(JSON.stringify(result)).not.toContain("PRIVATE");
  });
  it("Claude 도구 호출과 서브에이전트 기록을 구분한다", () => {
    const common = { session_id: "s", tool_use_id: "u", tool_name: "Bash", tool_input: { command: "SECRET" } };
    const result = parseTrace(stream({ ...common, hook_event_name: "PreToolUse" }, { ...common, hook_event_name: "PostToolUseFailure", error: "PRIVATE" }, { session_id: "s", agent_id: "a", hook_event_name: "SubagentStart" }, { session_id: "s", agent_id: "a", hook_event_name: "SubagentStop" }));
    expect(result.steps.map(s => s.state)).toEqual(["failed", "completed"]);
    expect(result.steps[1].actor).toBe("서브에이전트 관련 기록");
    expect(JSON.stringify(result)).not.toContain("SECRET");
    expect(JSON.stringify(result)).not.toContain("PRIVATE");
  });
  it("잘못된 시각·초과입력·중복종료·혼합형식을 거절한다", () => {
    for (const input of ["", "x".repeat(MAX_BYTES + 1), "null", JSON.stringify({ requests: [] }), JSON.stringify({ requests: [{ started_at: "yesterday" }] }), stream(event("item.completed", command), event("item.completed", command)), stream(event("item.completed", command), { session_id: "s", hook_event_name: "PostToolUse", tool_use_id: "u", tool_name: "Read" })]) expect(() => parseTrace(input)).toThrow();
  });
  it("그래프에 임의입력문자열 대신 고정 종류만 넣고 긴 기록은 구간 표시한다", () => {
    const result = parseTrace(JSON.stringify({ requests: Array.from({ length: 30 }, () => ({ endpoint: '"] --> hacked["SECRET' })) }));
    const graph = visibleSteps(result.steps, 20);
    expect(graph.some(step => step.title === "기타 요청")).toBe(true);
    expect(JSON.stringify(graph)).not.toContain("hacked");
    expect(graph.map(step => step.id)).not.toContain("s0");
    expect(graph).toHaveLength(16);
  });
  it("화면이 현재 세션 실시간 수집으로 오해되지 않게 한계를 보인다", () => {
    const html = renderToStaticMarkup(<ExecutionTrace />);
    for (const text of ["Cloud 실시간 연결은 아직 없습니다", "기록의 관측 순서", "공개 예시", "내 실행", "231.671초", "엑셀 원본 열기"]) {
      expect(html).toContain(text);
    }
    expect(html).toContain("aria-pressed=\"true\"");
  });
});

it("프로토타입 이름과 구분자가 다른 호출을 합치거나 제목 객체로 쓰지 않는다", () => {
  expect(() => parseTrace(stream(event("item.completed", { id: "x", type: "__proto__" })))).toThrow();
  const result = parseTrace(stream(
    { type: "thread.started", thread_id: "a" }, { type: "turn.started" },
    event("item.started", { id: "0:b", type: "command_execution" }),
    { type: "thread.started", thread_id: "a:1" },
    event("item.completed", { id: "b", type: "command_execution", status: "completed" }),
  ));
  expect(result.steps.map(s => s.state)).toEqual(["running", "completed"]);
  const hook = parseTrace(JSON.stringify({ session_id: "s", tool_use_id: "u", tool_name: "constructor", hook_event_name: "PreToolUse" }));
  expect(hook.steps[0].title).toBe("기타 도구");
});
it("달력에 없는 날짜를 거절하고 종료 증거가 없으면 성공으로 만들지 않는다", () => {
  expect(() => parseTrace(JSON.stringify({ requests: [{ started_at: "2026-02-30T00:00:00Z" }] }))).toThrow();
  const result = parseTrace(stream(event("item.updated", { ...command, status: "failed" }), event("item.completed", { ...command, status: "failed" })));
  expect(result.steps[0].state).toBe("failed");
  const noResponse = parseTrace(JSON.stringify({ requests: [{ started_at: "2026-12-03T00:00:00Z", finished_at: "2026-12-03T00:01:00Z" }] }));
  expect(noResponse.steps[0].state).toBe("unknown");
});
it("Claude 도구와 에이전트 수명주기의 키 공간을 분리한다", () => {
  const trace = parseTrace(stream(
    { session_id: "s", agent_id: "agent-lifecycle", tool_use_id: "a", tool_name: "Read", hook_event_name: "PreToolUse" },
    { session_id: "s", agent_id: "a", hook_event_name: "SubagentStop" },
  ));
  expect(trace.steps.map(s => [s.title, s.state])).toEqual([["파일 읽기", "running"], ["서브에이전트 수명주기", "completed"]]);
});
it("빈 값·공백·너무 긴 호출 식별자는 거절한다", () => {
  for (const id of ["", " ", "x".repeat(257)]) {
    expect(() => parseTrace(stream(event("item.completed", { ...command, id })))).toThrow();
    expect(() => parseTrace(JSON.stringify({ session_id: id, tool_use_id: "u", tool_name: "Read", hook_event_name: "PreToolUse" }))).toThrow();
  }
});
it("16단계 이하는 선택 위치와 무관하게 전체 그래프를 유지한다", () => {
  const trace = parseTrace(JSON.stringify(sample));
  expect(visibleSteps(trace.steps, 14)).toEqual(trace.steps);
});

it("원문 도구의 확인된 접수번호만 링크 입력에 남긴다", () => {
  const requests = [
    { endpoint: "document.xml", parameters: { rcept_no: "20261116000630" } },
    { endpoint: "document.xml", parameters: { rcept_no: "javascript:run()" } },
    { endpoint: "list.json", parameters: { rcept_no: "20261116000630" } },
  ];
  expect(parseTrace(JSON.stringify({ requests })).steps.map(step => step.receipt))
    .toEqual(["20261116000630", undefined, undefined]);
});

it("크기가 같은 다른 파일도 해시 대조에서 거절한다", async () => {
  const requests = [{ endpoint: "document.xml" }];
  const evidence = { bytes: 3, sha256: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" };
  const parsed = parseTrace(JSON.stringify({ requests, workbook: { ...evidence, path: "PRIVATE" } }));
  expect(parsed.workbook).toEqual(evidence);
  expect(parseTrace(JSON.stringify({ requests })).workbook).toBeUndefined();
  expect(() => parseTrace(JSON.stringify({ requests, workbook: { bytes: 3, sha256: "x" } }))).toThrow();
  await expect(matchesWorkbook(new Blob(["abc"]), evidence)).resolves.toBe(true);
  await expect(matchesWorkbook(new Blob(["abd"]), evidence)).resolves.toBe(false);
  await expect(matchesWorkbook(new Blob(["a"]), evidence)).resolves.toBe(false);
});
