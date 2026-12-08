import { GraphCanvas, type GraphPoint } from "../../components/GraphCanvas";
import { useState } from "react";
import { Network } from "lucide-react";
import status from "../../generated/system-status.json";
import { sourceBase } from "../../shared/repository";

function SourceText({ text }: { text: string }) {
  const chunks = text.split(
    /(\[[^\]]+\]\([^)]+\)|(?:src|tests|\.github)\/[A-Za-z0-9_./-]+)/g,
  );
  return (
    <>
      {chunks.map((chunk, index) => {
        const match = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(chunk);
        if (!match && /^(?:src|tests|\.github)\//.test(chunk))
          return (
            <a key={index} href={`${sourceBase}/${chunk}`}>
              {chunk}
            </a>
          );
        return match ? (
          <a key={index} href={`${sourceBase}/docs/${match[2]}`}>
            {match[1]}
          </a>
        ) : (
          <span key={index}>{chunk}</span>
        );
      })}
    </>
  );
}

const architecture = status.architecture;
const architecturePoints: GraphPoint[] = architecture.points.map(point => ({
  id: point.id,
  title: point.title,
  caption: point.status === "일부" ? "일부 구현" : point.status,
  tone: point.status === "구현" ? "ready" : point.status === "일부" ? "partial" : "missing",
  position: { x: point.column * 220, y: point.row * 128 },
}));

export function SystemMap() {
  const [selected, select] = useState(architecture.points[0].id);
  const point = architecture.points.find(item => item.id === selected) ?? architecture.points[0];
  return (
    <section id="system" className="workspace-panel section">
      <div className="workspace-title">
        <div><h2><Network size={22} />시스템 지도</h2><p>공통 도구, 첫 현금 업무와 검증의 연결을 확인하세요.</p></div>
        <a className="workspace-link" href={`${sourceBase}/${status.source}#system-map`}>구조 원본 ↗</a>
      </div>
      <div className="map-workspace">
        <div>
          <GraphCanvas label="시스템 구성 그래프" points={architecturePoints} links={architecture.links} selected={point.id} select={select} />
          <div className="map-jump" aria-label="시스템 역할 선택">
            {architecture.points.map(item => (
              <button key={item.id} type="button" aria-pressed={item.id === point.id} onClick={() => select(item.id)}>{item.title}</button>
            ))}
          </div>
        </div>
        <div className="workspace-detail" aria-live="polite">
          <span className="workspace-kicker">선택한 역할</span>
          <h3>{point.title}</h3>
          <p className="workspace-state">{point.status === "일부" ? "일부 구현" : point.status}</p>
          <p>{point.scope}</p>
          <p><SourceText text={point.evidence} /></p>
        </div>
      </div>
      <div className="workspace-next">
        <strong>다음 확인</strong>
        <p>{status.home.find(item => item.id === "next")?.text}</p>
        <a href={`${sourceBase}/docs/work-state.md`}>작업 상태 ↗</a>
      </div>
    </section>
  );
}
