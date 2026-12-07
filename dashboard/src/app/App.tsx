import { useEffect, useState } from "react";
import { CodeXml, Network, Route } from "lucide-react";
import { repository } from "../shared/repository";
import { SystemMap } from "../features/project-status/ProjectStatus";
import { ExecutionTrace } from "../features/execution-trace/ExecutionTrace";
import "./App.css";
import "./workspace.css";

export default function App() {
  const [activeSection, setActiveSection] = useState("execution-trace");
  useEffect(() => {
    function revealHashTarget() {
      const id = window.location.hash.slice(1);
      setActiveSection(id === "system" ? "system" : "execution-trace");
      // A direct link can arrive before React creates its target.
      document.getElementById(id)?.scrollIntoView({ block: "start" });
    }
    revealHashTarget();
    window.addEventListener("hashchange", revealHashTarget);
    return () => window.removeEventListener("hashchange", revealHashTarget);
  }, []);

  return (
    <div className="shell workspace-shell">
      <aside>
        <a className="brand" href="#overview">
          <span className="brand-icon">D</span>Dartness
        </a>
        <p className="sidebar-label">워크스페이스</p>
        <nav aria-label="화면 메뉴">
          <a href="#execution-trace" aria-current={activeSection === "execution-trace" ? "location" : undefined}>
            <Route size={18} />실행 경로
          </a>
          <a href="#system" aria-current={activeSection === "system" ? "location" : undefined}>
            <Network size={18} />시스템 지도
          </a>
        </nav>
        <div className="sidebar-bottom">
          <a href={repository}>
            <CodeXml size={16} /> GitHub 저장소
          </a>
        </div>
      </aside>
      <main id="overview">
        <header className="workspace-hero">
          <div>
            <h1>공시 조사 워크스페이스</h1>
            <p>결과가 만들어진 과정과 시스템의 현재 구성을 확인하세요.</p>
          </div>
        </header>
        <ExecutionTrace />
        <SystemMap />
      </main>
    </div>
  );
}
