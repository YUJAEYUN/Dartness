import { useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { Archive, FileSpreadsheet, Route, Upload } from "lucide-react";
import { Button } from "../../components/ui/button";
import { GraphCanvas, type GraphPoint } from "../../components/GraphCanvas";
import { repository } from "../../shared/repository";
import { CashReview } from "./CashReview";
import { CashReviewConditionError } from "./cash-review";
import { MAX_BYTES, matchesWorkbook, parseStoredExecution, visibleSteps, type Step, type Trace } from "./trace";
import sample from "./sample.json";
import "./trace.css";

const labels = { running: "종료 미기록", completed: "완료 기록", failed: "실패 기록", unknown: "상태 미확인" };
const tones = { running: "partial", completed: "ready", failed: "failed", unknown: "missing" } as const;
const time = (value: string | null) => value ? new Date(value).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", hour12: false }) : "기록 없음";
const initial = parseStoredExecution(JSON.stringify(sample));
const archiveRef = "e78e67e7ce357a917e5dd178010096539d48a195";

function stepDetail(step: Step) {
  const source = step.receipt ? `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${step.receipt}` : null;
  return <>
    <span className="workspace-kicker">선택한 단계</span>
    <h3>{step.title}</h3>
    <p className={`workspace-state tone-${tones[step.state]}`}>{labels[step.state]}</p>
    <dl className="step-time">
      <div><dt>시작</dt><dd>{time(step.started)}</dd></div>
      <div><dt>종료</dt><dd>{time(step.ended)}</dd></div>
    </dl>
    {source && <p><a href={source}>DART 원문 열기 ↗</a></p>}
    <ul>{step.details.map(detail => <li key={detail}>{detail}</li>)}</ul>
    <details><summary>응답 근거 보기</summary><ul>{step.responseDetails?.map(detail => <li key={detail}>{detail}</li>)}</ul></details>
    <small>원본 요청·이벤트 순번 {step.sourceOrdinal} · 한국 시간</small>
  </>;
}

const narrowScreen = "(max-width: 580px)";
function subscribeScreen(change: () => void) {
  const query = window.matchMedia(narrowScreen);
  query.addEventListener("change", change);
  return () => query.removeEventListener("change", change);
}
const isNarrow = () => window.matchMedia(narrowScreen).matches;
const isServerNarrow = () => false;

function TraceView({ trace, selected, select, workbook }: {
  trace: Trace; selected: number; select: (index: number) => void; workbook: ReactNode;
}) {
  const step = trace.steps[selected];
  const narrow = useSyncExternalStore(subscribeScreen, isNarrow, isServerNarrow);
  const [columns, limit] = narrow ? [2, 6] : [4, 16];
  const visible = visibleSteps(trace.steps, selected, limit);
  const offset = trace.steps.indexOf(visible[0]);
  const points: GraphPoint[] = visible.map((item, i) => {
    const row = Math.floor(i / columns), column = i % columns;
    return {
      id: item.id, title: item.title, caption: `${String(offset + i + 1).padStart(2, "0")} · ${labels[item.state]}`, tone: tones[item.state],
      position: { x: (row % 2 ? columns - column - 1 : column) * 220, y: row * 110 },
    };
  });
  const links = points.slice(1).map((point, index) => ({ from: points[index].id, to: point.id }));
  return <>
    <div className="trace-workspace">
      <div className="trace-steps" aria-label="실행 단계">
        <header><strong>실행 단계</strong><span>{trace.steps.length}건</span></header>
        {trace.steps.map((item, index) => (
          <button type="button" key={item.id} aria-pressed={index === selected} onClick={() => select(index)}>
            <span>{String(index + 1).padStart(2, "0")}</span>
            <span><strong>{item.title}</strong><small>{labels[item.state]}</small></span>
          </button>
        ))}
      </div>
      <div className="trace-graph">
        <GraphCanvas key={`${trace.source}-${trace.steps.length}-${columns}-${points[0].id}`} label="저장된 실행 경로 그래프" points={points} links={links} selected={step.id}
          select={id => select(trace.steps.findIndex(item => item.id === id))} observed />
        <p className="workspace-note">점선은 실행 기록의 관측 순서입니다.{trace.steps.length > limit && ` 선택한 단계 주변 ${limit}건을 표시합니다.`}</p>
      </div>
      <div className="workspace-detail" aria-live="polite">{stepDetail(step)}</div>
    </div>
    {workbook}
    <details className="trace-limits">
      <summary>기록의 출처와 확인 범위</summary>
      <p>{trace.source} · 표시하지 않은 이벤트 {trace.ignored}개</p>
      <ul>{trace.notes.map(note => <li key={note}>{note}</li>)}</ul>
    </details>
  </>;
}

export function ExecutionTrace() {
  const [tab, setTab] = useState<"example" | "imported">("example");
  const [imported, setImported] = useState<(ReturnType<typeof parseStoredExecution> & { id: number }) | null>(null);
  const [selected, select] = useState(0);
  const [error, setError] = useState("");
  const [comparison, setComparison] = useState("");
  const loadSequence = useRef(0);
  const compareSequence = useRef(0);
  const example = tab === "example";
  const execution = example ? initial : imported;
  const trace = execution?.trace;
  const reviewFiles = execution?.reviewFiles;
  const expectedWorkbook = reviewFiles?.workbook ?? trace?.workbook;

  function chooseTab(next: typeof tab) {
    setTab(next);
    select(0);
  }

  async function load(file: File) {
    const current = ++loadSequence.current;
    try {
      if (file.size > MAX_BYTES) throw Error("2MiB 이하의 기록을 선택하세요.");
      const result = parseStoredExecution(await file.text());
      if (current !== loadSequence.current) return;
      compareSequence.current++;
      setImported({ ...result, id: current });
      setComparison("");
      chooseTab("imported");
      setError("");
    } catch (failure) {
      if (current !== loadSequence.current) return;
      const reason = failure instanceof CashReviewConditionError ? failure.message : "기록을 열 수 없습니다.";
      setError(`${reason} 기존 기록을 유지합니다.`);
    }
  }

  async function compare(file: File) {
    if (!expectedWorkbook) return;
    const current = ++compareSequence.current;
    setComparison("엑셀을 대조하고 있습니다.");
    try {
      const matches = await matchesWorkbook(file, expectedWorkbook);
      if (current === compareSequence.current)
        setComparison(matches ? "기록과 같은 엑셀입니다." : "기록과 엑셀의 크기 또는 해시가 일치하지 않습니다.");
    } catch {
      if (current === compareSequence.current) setComparison("이 브라우저에서 엑셀을 대조하지 못했습니다.");
    }
  }

  const workbook = (trace || reviewFiles) && <div className="trace-artifact">
    <FileSpreadsheet size={22} />
    <div>
      <h3>실행 결과물</h3>
      {example
        ? <><p>공개 표본 실행과 같은 보관본에 있는 엑셀입니다. 개별 요청과 엑셀 셀의 연결은 기록에 없습니다.</p>
          <a href={`${repository}/blob/${archiveRef}/matches.xlsx`}>엑셀 원본 열기 ↗</a></>
        : expectedWorkbook
          ? <><p>{reviewFiles?.binding === "matching_rows"
            ? "엑셀에 표시된 검색 날짜·기준 금액·처리 건수·충족 결과를 보고서와 대조했습니다. 파일을 선택하면 같은 엑셀인지 확인합니다."
            : "같은 실행에서 받은 엑셀을 선택해 기록과 대조할 수 있습니다."}</p>
            <label className="workspace-file"><Upload size={15} /> 엑셀 선택
              <input type="file" accept=".xlsx" onChange={event => { const file = event.target.files?.[0]; if (file) void compare(file); event.target.value = ""; }} />
            </label>
            {comparison && <p className="trace-comparison" role="status">{comparison}</p>}</>
          : <p>이 기록에는 결과 파일 대조 정보가 없습니다.</p>}
      {expectedWorkbook && <details><summary>파일 확인 정보</summary>
        <p>엑셀 {expectedWorkbook.bytes.toLocaleString("ko-KR")}바이트 · SHA-256 <code>{expectedWorkbook.sha256}</code></p>
        {reviewFiles && <p>원본 보고서 {reviewFiles.source.bytes.toLocaleString("ko-KR")}바이트 · SHA-256 <code>{reviewFiles.source.sha256}</code></p>}
      </details>}
    </div>
  </div>;

  return (
    <section id="execution-trace" className="workspace-panel section">
      <div className="workspace-title">
        <div><h2><Route size={22} />실행 경로</h2><p>도구 요청에서 원문과 결과물까지 확인하세요.</p></div>
        <label className="workspace-file"><Upload size={16} /> 실행 기록 열기
          <input type="file" accept=".json,.jsonl" onChange={event => { const file = event.target.files?.[0]; if (file) void load(file); event.target.value = ""; }} />
        </label>
      </div>
      <div className="trace-switch" aria-label="표시할 실행">
        <Button variant="outline" aria-pressed={example} onClick={() => chooseTab("example")}>공개 예시</Button>
        <Button variant="outline" aria-pressed={!example} onClick={() => chooseTab("imported")}>내 실행</Button>
        {example
          ? <a href={`${repository}/blob/${archiveRef}/report.json`}>2026. 12. 3. 표본 실행 기록 ↗</a>
          : imported && <span>가져온 파일 · 출처 미인증</span>}
      </div>
      {error && <p className="workspace-alert" role="alert">{error}</p>}
      {execution?.review && <CashReview key={example ? "example" : imported?.id} review={execution.review} />}
      {trace && <TraceView trace={trace} selected={selected} select={select} workbook={workbook} />}
      {!trace && execution?.review && <>
        {workbook}
        <p className="workspace-note">이 보고서에는 도구 단계가 없습니다. 도구 단계는 해당 실행의 기록 파일에서 확인할 수 있습니다.</p>
      </>}
      {!execution && <div className="workspace-empty"><Archive size={25} /><h3>가져온 실행 기록이 없습니다</h3><p>실행 후 저장한 JSON 또는 JSONL을 열면 여기에 표시됩니다.</p></div>}
      <p className="workspace-note">저장 파일은 브라우저에서만 처리합니다. Cloud 실시간 연결은 아직 없습니다.</p>
    </section>
  );
}
