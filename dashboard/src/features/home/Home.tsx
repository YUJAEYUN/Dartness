import type { ReactNode } from "react";
import status from "../../generated/system-status.json";
import { sourceBase, repository } from "../../shared/repository";
import type { Snapshot } from "../../shared/snapshot";

function OpenWork({ snapshot }: { snapshot: Snapshot | null }) {
  const open = snapshot?.pulls.filter((row) => row.state === "open") ?? [];
  return (
    <section id="active-work" className="panel">
      <div className="section-title">
        <h2>진행 작업</h2>
        <a href={`${repository}/pulls`}>전체 PR</a>
      </div>
      <p className="muted">
        열린 PR 기준입니다. 작업자가 지금 실행 중인지는 확인하지 않습니다.
      </p>
      {!snapshot ? (
        <p role="status">GitHub 작업 상태를 아직 확인하지 못했습니다.</p>
      ) : open.length ? (
        <ul className="rows">
          {open.slice(0, 3).map((row) => (
            <li key={row.number}>
              <a href={row.url}>#{row.number} {row.title}</a>
              <span className="badge">열린 PR</span>
            </li>
          ))}
        </ul>
      ) : (
        <p>조회 자료에 열린 PR이 없습니다. 남은 작업이 모두 끝났다는 뜻은 아닙니다.</p>
      )}
      {open.length > 3 && <p>전체 {open.length}건 중 최근 3건입니다.</p>}
    </section>
  );
}

export function Home({
  snapshot,
  children,
}: {
  snapshot: Snapshot | null;
  children: ReactNode;
}) {
  const vision = status.home.find((row) => row.id === "vision")!;
  const goal = status.home.find((row) => row.id === "milestone")!;
  const next = status.home.find((row) => row.id === "next")!;
  const waiting = status.requests.filter((row) => row.state === "대기");
  return (
    <div className="home">
      <section className="home-goal" aria-labelledby="goal-title">
        <div>
          <p className="eyebrow">PRODUCT VISION</p>
          <p>{vision.text}</p>
        </div>
        <span className="badge">현재 목표</span>
        <h2 id="goal-title">{goal.text}</h2>
        <p>조건에 맞는 법인을 원문 근거와 함께 확인하는 첫 번째 조회 기능입니다.</p>
        <a href={`${sourceBase}/${goal.source}`}>목표와 기준 확인 →</a>
      </section>
      <section
        id="action-needed"
        className={`home-action ${waiting.length ? "needs-action" : ""}`}
      >
        <div className="section-title">
          <h2>내가 결정할 일</h2>
          <span className={`badge ${waiting.length ? "amber" : ""}`}>
            {waiting.length ? `${waiting.length}건 대기` : "등록된 대기 요청 없음"}
          </span>
        </div>
        <p className="muted">
          배포된 문서에 등록된 요청입니다. 미결 기준 전체가 지금 답해야 할 요청은 아닙니다.
        </p>
        {status.requests.map((row) => (
          <p key={row.id}>
            <span className="badge">{row.state}</span> {row.text}{" "}
            <a href={`${sourceBase}/${row.source}`}>근거</a>
          </p>
        ))}
      </section>
      {children}
      <section
        id="home-verification"
        className="home-verification"
        aria-labelledby="verification-title"
      >
        <div className="section-title">
          <h2 id="verification-title">검증된 것과 남은 것</h2>
          <span className="muted">각 범위의 근거를 따로 확인하세요</span>
        </div>
        <div className="assurance-grid">
          {status.assurance.map((row) => (
            <article key={row.id} className="assurance-card">
              <span className={`badge ${row.state === "확인됨" ? "success" : row.state === "막힘" ? "amber" : ""}`}>
                {row.state}
              </span>
              <h3>{row.label}</h3>
              <p>{row.text}</p>
              <a href={`${sourceBase}/${row.source}`}>검증 범위와 근거 →</a>
            </article>
          ))}
        </div>
      </section>
      <div className="home-work-grid">
        <OpenWork snapshot={snapshot} />
        <section className="panel home-next">
          <p className="eyebrow">NEXT STEP</p>
          <h2>다음 작업</h2>
          <p>{next.text}</p>
          <a href={`${sourceBase}/${next.source}`}>작업 상태와 남은 범위 →</a>
        </section>
      </div>
      <p className="muted home-provenance">
        홈 목표·결정·검증 범위는 배포 문서 기준입니다.{" "}
        <a href={`${sourceBase}/${status.source}`}>원본</a> · 해시{" "}
        {status.sourceSha256.slice(0, 12)}. GitHub 조회 시점과 다를 수 있습니다.
      </p>
    </div>
  );
}
