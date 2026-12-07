import { Flowchart } from "../../components/Flowchart";
import { GraphCanvas, type GraphPoint } from "../../components/GraphCanvas";
import { useState } from "react";
import { BookOpen, CircleHelp, GitBranch, Network } from "lucide-react";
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

export function ProjectStatus() {
  return (
    <>
      <section id="query-policy" className="panel">
        <div className="section-title">
          <h2>
            <BookOpen size={21} />
            합의한 공통 조회 조건
          </h2>
          <a href={`${sourceBase}/${status.policySource}`}>계약 원본</a>
        </div>
        <p className="muted">
          사용자와 합의한 정책입니다. 실제 지원 범위는 아래 구현 상태를
          확인하세요.
        </p>
        <details>
          <summary>선택한 기준 {status.queryPolicy.length}개 확인</summary>
          <dl className="policy-grid">
            {status.queryPolicy.map((item) => (
              <div key={item.id}>
                <dt>{item.label}</dt>
                <dd>{item.value}</dd>
              </div>
            ))}
          </dl>
        </details>
        <small>
          원본: {status.policySource} · 원본 해시{" "}
          {status.policySha256.slice(0, 12)}
        </small>
      </section>
      <section id="query-types" className="panel">
        <div className="section-title">
          <h2>
            <BookOpen size={21} />
            올인원 조회 범위
          </h2>
          <a href={`${sourceBase}/${status.catalogSource}`}>유형 명세</a>
        </div>
        <p className="muted">
          사용자가 요청한 조회 유형입니다. 구현 범위는 각 카드의 상태를
          확인하세요. 유형을 누르면 입력·결과·근거·아직 정하지 않은 기준을 펼칠
          수 있습니다.
        </p>
        <div className="query-type-list">
          {status.queryTypes.map((item) => (
            <details key={item.id} className="query-type">
              <summary>
                <strong>{item.name}</strong>
                <span
                  className={`badge ${item.status === "일부" ? "amber" : item.status === "구현" ? "success" : ""}`}
                >
                  {item.status === "일부" ? "일부 구현" : item.status}
                </span>
              </summary>
              <dl>
                <dt>입력</dt>
                <dd>{item.input}</dd>
                <dt>확인할 결과</dt>
                <dd>{item.result}</dd>
                <dt>필요한 근거</dt>
                <dd>{item.evidence}</dd>
                <dt>확인 필요·아직 정하지 않은 것</dt>
                <dd>{item.unresolved}</dd>
              </dl>
            </details>
          ))}
        </div>
        <small>
          원본: {status.catalogSource} · 원본 해시{" "}
          {status.catalogSha256.slice(0, 12)}
        </small>
      </section>

      <section id="decisions" className="panel">
        <div className="section-title">
          <h2>
            <CircleHelp size={21} />
            현금 조회에서 아직 정하지 않은 것
          </h2>
          <span className="badge amber">{status.decisions.length}개 미결</span>
        </div>
        <p className="muted">
          다음 항목은 기준을 확정하기 전에 함께 정할 질문입니다. 모두 지금
          답해야 하는 승인 요청은 아닙니다.
        </p>
        <ul className="rows">
          {status.decisions.map((item) => (
            <li key={item.question}>
              <div>
                <strong>{item.question}</strong>
                <small>
                  영향받는 단계:{" "}
                  {item.affected
                    .split(",")
                    .map(
                      (id) =>
                        status.stages.find((s) => s.id === id.trim())?.name ??
                        id,
                    )
                    .join(" · ")}
                </small>
              </div>
              <a href={`${sourceBase}/${status.source}#답을-기다리는-결정`}>
                근거
              </a>
            </li>
          ))}
        </ul>
      </section>
      <section id="next" className="panel">
        <div className="section-title">
          <h2>
            <BookOpen size={21} />
            도달한 구현 범위와 후속 계획
          </h2>
          <span className="muted">‘지금’은 도달한 구현 범위입니다. 진행 작업은 홈의 열린 PR에서 확인하세요.</span>
        </div>
        <ul className="rows">
          {status.next.map((item) => (
            <li key={item.task}>
              <div>
                <span className="badge">{item.group}</span>
                <p className="next-task">{item.task}</p>
                <small>{item.status}</small>
              </div>
            </li>
          ))}
        </ul>
      </section>
      <details className="panel">
        <summary>규칙별 검사 근거 확인</summary>
        <ul className="rows">
          {status.rules.map((item) => (
            <li key={item.id}>
              <div>
                <strong>
                  {item.id} · {item.description}
                </strong>
                <p className="source-evidence">
                  <SourceText text={item.evidence} />
                </p>
              </div>
            </li>
          ))}
        </ul>
      </details>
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

export function ProductFlow() {
  const [selected, setSelected] = useState(status.stages[0].id);
  const stage =
    status.stages.find((item) => item.id === selected) ?? status.stages[0];
  return (
<section id="cash-path" className="panel system-panel">
        <div className="section-title">
          <h2>
            <GitBranch size={21} />
            현금 조회 경로의 구현 상태
          </h2>
          <a href={`${sourceBase}/${status.source}`}>기준 원문</a>
        </div>
        <p className="muted">
          어느 단계가 준비됐고 무엇이 남았는지 확인하세요. 단계의 구현 여부는
          docs의 검토 기록이며, CI 통과와 공시 전반의 정확성은 별개입니다.
        </p>
        <div className="legend">
          <span className="badge success">구현</span>
          <span className="badge amber">일부 구현</span>
          <span className="badge">미구현</span>
        </div>
        <Flowchart diagram={status.diagram} />
        <div className="stage-list" aria-label="단계별 구현 상태">
          {status.stages.map((item) => (
            <button
              key={item.id}
              className={`stage-button state-${item.status}`}
              aria-pressed={selected === item.id}
              onClick={() => setSelected(item.id)}
            >
              <strong>{item.name}</strong>
              <span>{item.status === "일부" ? "일부 구현" : item.status}</span>
            </button>
          ))}
        </div>
        <div className="stage-detail" aria-live="polite">
          <h3>
            {stage.name} <span className="badge">{stage.status}</span>
          </h3>
          <p>
            <strong>남은 범위</strong>
            <br />
            {stage.missing}
          </p>
          <p className="source-evidence">
            <strong>구현·검사 근거</strong>
            <br />
            <SourceText text={stage.evidence} />
          </p>
        </div>
        <small>
          원본: {status.source} · 원본 해시 {status.sourceSha256.slice(0, 12)} ·
          배포 코드와 함께 생성
        </small>
      </section>
  );
}
