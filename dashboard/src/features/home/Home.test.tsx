import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Home } from "./Home";
import type { Snapshot } from "../../shared/snapshot";

const snapshot: Snapshot = {
  generatedAt: "2026-12-02T00:00:00Z", repository: "YUJAEYUN/Dartness",
  limited: false, issues: [], pulls: [], runs: [],
};
describe("목표 중심 홈", () => {
  it("연결 미확인을 전체 완료로 표시하지 않는다", () => {
    const html = renderToStaticMarkup(<Home snapshot={null}><p>제품 흐름도</p></Home>);
    expect(html).toContain("전체 해석 에이전트 권한");
    expect(html).toContain("막힘");
    expect(html).toContain("작업 상태를 아직 확인하지 못했습니다");
    expect(html).toContain("미결 기준 전체가 지금 답해야 할 요청은 아닙니다");
  });
  it("열린 PR 없음은 전체 작업 완료가 아니다", () => {
    const html = renderToStaticMarkup(<Home snapshot={snapshot}>{null}</Home>);
    expect(html).toContain("남은 작업이 모두 끝났다는 뜻은 아닙니다");
  });
  it("닫힌 PR은 진행 작업에 넣지 않고 실제 실행으로 단정하지 않는다", () => {
    const pulls = [
      { number: 1, title: "열린 변경", state: "open", url: "https://github.com/YUJAEYUN/Dartness/pull/1", updatedAt: snapshot.generatedAt },
      { number: 2, title: "이미 병합", state: "merged", url: "https://github.com/YUJAEYUN/Dartness/pull/2", updatedAt: snapshot.generatedAt },
    ];
    const html = renderToStaticMarkup(<Home snapshot={{ ...snapshot, pulls }}>{null}</Home>);
    expect(html).toContain("열린 변경");
    expect(html).not.toContain("이미 병합");
    expect(html).toContain("지금 실행 중인지는 확인하지 않습니다");
  });
});
