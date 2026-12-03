import { useRef, useState } from "react";
import { Flowchart } from "../../components/Flowchart";
import { MAX_BYTES, diagramFor, parseTrace, type Trace } from "./trace";
import sample from "./sample.json";
import "./trace.css";
const labels = { running: "종료 미기록", completed: "완료 기록", failed: "실패 기록", unknown: "상태 미확인" };
const time = (value: string | null) => value ? `${new Date(value).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", hour12: false })} (한국 시간)` : "미관측";
const initial = parseTrace(JSON.stringify(sample));
export function TraceView({ trace, selected, select }: { trace: Trace; selected: number; select: (index: number) => void }) {
  const step = trace.steps[selected];
  return <>
    <p><strong>{trace.source}</strong> · {trace.steps.length}단계 · 표시하지 않은 이벤트 {trace.ignored}개</p>
    <p className="notice">점선은 저장 기록의 관측 순서입니다. 의존성·분기·병렬 관계를 입증하지 않습니다. 완료는 결과의 정확성이나 도구 작업의 성공 인증과 다릅니다.</p>
    <Flowchart diagram={diagramFor(trace.steps, selected)} label="저장 기록에서 관측한 단계 순서. 단계 버튼을 선택하면 상세를 볼 수 있습니다." />
    {trace.steps.length > 24 && <p>그래프는 선택 단계 주변 최대 24개를 표시합니다. 아래 목록에는 전체 단계가 있습니다.</p>}
    <div className="trace-columns"><div className="trace-steps" aria-label="실행 단계">
      {trace.steps.map((item, index) => <button type="button" key={item.id} aria-pressed={index === selected} onClick={() => select(index)}>
        {index + 1}. {item.title} · {labels[item.state]}
      </button>)}
    </div><div className="card trace-detail" aria-live="polite">
      {step && <><h3>{selected + 1}. {step.title}</h3><p>{labels[step.state]} · {step.actor}</p>
        <p>시작: {time(step.started)}<br />종료: {time(step.ended)}</p>
        <ul>{step.details.filter(detail => !detail.startsWith("응답 ")).map(detail => <li key={detail}>{detail}</li>)}</ul>
        <details><summary>응답 근거 보기</summary><ul>{step.details.filter(detail => detail.startsWith("응답 ")).map(detail => <li key={detail}>{detail}</li>)}</ul></details>
        <p className="muted">근거 위치 · 원본 요청/이벤트 순번(빈 줄 제외): {step.sourceOrdinal}</p>
      </>}
    </div></div>
    <details><summary>관측하지 못한 것과 기록의 한계</summary><ul>{trace.notes.map(note => <li key={note}>{note}</li>)}
      <li>에이전트의 분기 이유·판단 요약과 호출 부모 관계는 이번 화면에서 수집하지 않습니다.</li>
      <li>저장 파일의 작성자·진위와 현재 실행 중인 세션의 전체 행동은 인증하지 않습니다.</li>
    </ul></details>
  </>;
}
export function ExecutionTrace() {
  const [trace, setTrace] = useState(initial);
  const [selected, select] = useState(0);
  const [origin, setOrigin] = useState("실제 보관 예제 · 실행 47037792946 · 2026-12-03 · 요청 메타데이터만 포함");
  const [error, setError] = useState("");
  const generation = useRef(0);
  async function load(file: File) {
    const current = ++generation.current;
    try {
      if (file.size > MAX_BYTES) throw Error("2MiB 이하의 기록을 선택하세요.");
      const text = await file.text();
      const result = parseTrace(text);
      if (current !== generation.current) return;
      setTrace(result); select(0); setOrigin("직접 가져온 저장 파일 · 출처 미인증"); setError("");
    } catch {
      if (current === generation.current) setError("기록을 읽지 못했습니다. 형식·크기·이벤트 식별자·시각을 확인하세요. 현재 보이는 기록은 변경하지 않았습니다.");
    }
  }
  return <section id="execution-trace" className="section">
    <h2>조사 실행 기록</h2>
    <p>실제 도구 기록으로 관측 순서를 확인합니다. 현재 Cloud 세션을 실시간 추적하는 화면은 아닙니다.</p>
    <p className="muted">{origin}</p>
    <p>출처: <a href="https://github.com/YUJAEYUN/Dartness/blob/e78e67e7ce357a917e5dd178010096539d48a195/report.json" target="_blank" rel="noreferrer">실제 보관 예제 원본</a> · 직접 가져온 파일의 진위는 별도로 확인해야 합니다.</p>
    <label>저장 기록 가져오기 <input type="file" accept=".json,.jsonl" onChange={event => { const file = event.target.files?.[0]; if (file) void load(file); event.target.value = ""; }} /></label>
    <button type="button" onClick={() => { generation.current++; setTrace(initial); select(0); setOrigin("실제 보관 예제 · 실행 47037792946 · 2026-12-03 · 요청 메타데이터만 포함"); setError(""); }}>실제 보관 예제로 돌아가기</button>
    <p className="muted">DART report.json/requests.json, Codex exec JSONL, Claude 도구 훅 JSONL을 읽습니다. 파일은 브라우저 메모리에서만 처리하며 이 기능은 업로드·자동 저장하지 않습니다. 원시 명령·출력·프롬프트는 표시하지 않습니다.</p>
    {error && <p role="alert">{error}</p>}
    <TraceView trace={trace} selected={selected} select={select} />
  </section>;
}
