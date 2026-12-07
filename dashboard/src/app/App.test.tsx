import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import App from "./App";

it("대시보드 메뉴와 본문에 실행 경로와 시스템 지도를 표시한다", () => {
  const html = renderToStaticMarkup(<App />);
  const nav = html.match(/<nav[^>]*>(.*?)<\/nav>/)?.[1] ?? "";
  expect([...nav.matchAll(/href="([^"]+)"/g)].map((link) => link[1])).toEqual([
    "#execution-trace",
    "#system",
  ]);
  expect(html).toContain('id="execution-trace"');
  expect(html).toContain('id="system"');
  expect(html).toContain("구조 원본");
  expect(html).not.toContain("개발 현황과 검증 기록");
  expect(html).not.toContain('id="project-detail"');
});
