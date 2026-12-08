import { describe, expect, it, vi } from "vitest";
import { collectSnapshot } from "./github-snapshot.mjs";
import { parseSnapshot, safeLink } from "./snapshot-schema.mjs";
const issue = {
  number: 13,
  title: "관리 화면",
  state: "closed",
  html_url: "https://github.com/YUJAEYUN/Dartness/issues/13",
  updated_at: "2026-11-20T00:00:00Z",
  body: "not published",
  token: "not published",
};
function responses(issues = [issue]) {
  return vi.fn(async (url) => ({
    ok: true,
    status: 200,
    json: async () =>
      url.includes("/issues?")
        ? issues
        : url.includes("/pulls?")
          ? []
          : { workflow_runs: [] },
  }));
}
describe("수동 스냅샷 갱신", () => {
  it("저장 전에 스냅샷의 목록·저장소·링크를 검사한다", async () => {
    const collected = await collectSnapshot(responses());
    expect(parseSnapshot(collected)).toEqual(collected);
    expect(() => parseSnapshot({})).toThrow();
    expect(() => parseSnapshot({ ...collected, repository: "other" })).toThrow();
    for (const url of [
      "javascript:alert(1)",
      "https://github.com.evil.test/YUJAEYUN/Dartness/issues/1",
      "https://github.com/other/repo/issues/1",
    ]) expect(safeLink(url)).toBe(false);
    expect(safeLink(issue.html_url)).toBe(true);
  });
  it("종료 상태를 유지하고 본문·토큰 필드를 배포하지 않는다", async () => {
    const fetcher = responses();
    const result = await collectSnapshot(
      fetcher,
      new Date("2026-11-20T01:00:00Z"),
    );
    expect(result.issues[0].state).toBe("closed");
    expect(result.generatedAt).toBe("2026-11-20T01:00:00.000Z");
    expect(JSON.stringify(result)).not.toContain("not published");
    expect(fetcher).toHaveBeenCalledTimes(3);
    expect(fetcher.mock.calls[0][1].headers).not.toHaveProperty(
      "Authorization",
    );
  });
  it("429 응답을 정상 자료나 빈 작업 목록으로 대체하지 않는다", async () => {
    await expect(
      collectSnapshot(async () => ({ ok: false, status: 429 })),
    ).rejects.toThrow("HTTP 429");
  });
  it("목록 누락을 정상 상태로 대체하지 않는다", async () => {
    await expect(
      collectSnapshot(async () => ({ ok: true, json: async () => ({}) })),
    ).rejects.toThrow("목록");
  });
  it("요청 장애를 삼키지 않는다", async () => {
    await expect(
      collectSnapshot(async () => {
        throw new Error("timeout");
      }),
    ).rejects.toThrow("timeout");
  });
  it("변조된 원본 링크를 거절한다", async () => {
    await expect(
      collectSnapshot(
        responses([{ ...issue, html_url: "https://evil.example/issues/13" }]),
      ),
    ).rejects.toThrow("원본 링크");
  });
  it("GitHub issue 목록에 섞인 PR을 진행 이슈로 표시하지 않는다", async () => {
    const result = await collectSnapshot(
      responses([{ ...issue, pull_request: {} }]),
    );
    expect(result.issues).toEqual([]);
  });
});
