import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { Home } from "./Home";

vi.mock("../../generated/system-status.json", async (importOriginal) => {
  const original = await importOriginal<{ default: typeof import("../../generated/system-status.json") }>();
  return {
    default: {
      ...original.default,
      requests: [
        { id: "choose", state: "대기", text: "실행 호스트 선택", source: "docs/work-state.md" },
        { id: "later", state: "보류", text: "나중에 결정할 기준", source: "docs/work-state.md" },
      ],
    },
  };
});

it("지금 답할 요청만 대기 건수에 넣고 보류는 구분한다", () => {
  const html = renderToStaticMarkup(<Home snapshot={null}>{null}</Home>);
  expect(html).toContain("1건 대기");
  expect(html).toContain("실행 호스트 선택");
  expect(html).toContain("보류");
  expect(html).not.toContain("등록된 대기 요청 없음");
});
