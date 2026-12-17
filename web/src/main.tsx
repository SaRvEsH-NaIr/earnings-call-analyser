import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ChartNoAxesColumnIncreasing,
  Check,
  ChevronDown,
  ChevronRight,
  Clock3,
  FileText,
  Info,
  Layers,
  Send,
  Sparkles,
  SquareCheckBig,
  X,
  CircleSlash,
  TrendingUp,
  Building2,
  CalendarDays,
  ArrowUpRight,
  UserRound,
} from "lucide-react";
import "@fontsource-variable/manrope/index.css";
import "./style.css";
import { groupPromises, type PromiseCard } from "./promises";
import {
  api,
  type Card,
  type Company,
  type Reply,
  type Summary,
  type Source,
} from "./api";

const name = (s: string) =>
  s
    .split("_")
    .map((x) => x[0].toUpperCase() + x.slice(1))
    .join(" ");
const period = (q: string) => q.split("_").reverse().join(" ");
const metrics: Record<string, string> = {
  operating_margin: "Operating margin",
  pbdit_margin: "PBDIT margin",
  revenue_growth_cc_yoy: "Revenue growth · CC YoY",
  revenue_growth_yoy: "Revenue growth · YoY",
  attrition_ltm: "Attrition · LTM",
  free_cash_flow: "Free cash flow",
};
function Waves() {
  return (
    <svg
      className="waves"
      viewBox="0 0 400 300"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path
        fill="#79b9fc"
        opacity=".34"
        d="M0 104C140 125 204 26 400 15V300H0Z"
      />
      <path
        fill="#328ae5"
        opacity=".36"
        d="M0 145C143 192 267 87 400 74V300H0Z"
      />
      <path
        fill="#a8dfff"
        opacity=".63"
        d="M0 190C155 192 246 100 400 134V300H0Z"
      />
      <path
        fill="#1973d0"
        opacity=".43"
        d="M0 236C172 222 265 141 400 149V300H0Z"
      />
    </svg>
  );
}
function Sidebar({
  evaluation,
  set,
}: {
  evaluation: boolean;
  set: (x: boolean) => void;
}) {
  return (
    <aside>
      <Waves />
      <div className="brand">
        <span className="bars">
          <i />
          <i />
          <i />
        </span>
        CallScope
      </div>
      <nav>
        <button
          aria-current={!evaluation ? "page" : undefined}
          onClick={() => set(false)}
        >
          <FileText />
          Claim tracker
        </button>
        <button
          aria-current={evaluation ? "page" : undefined}
          onClick={() => set(true)}
        >
          <SquareCheckBig />
          Evaluation
        </button>
      </nav>
      <footer>
        <Info size={19} />
        <span>
          Research support only
          <br />
          Not investment advice.
        </span>
      </footer>
    </aside>
  );
}
function Header({
  list,
  company,
  quarter,
  select,
}: {
  list: Company[];
  company: string;
  quarter: string;
  select: (c: string, q: string) => void;
}) {
  const qs = list.find((x) => x.company === company)?.quarters ?? [];
  return (
    <header className="tracker-header">
      <div className="call-title">
        <h1>Claim tracker</h1>
        <p key={company + quarter}>
          {name(company)} <span>·</span> {period(quarter)} earnings call
        </p>
      </div>
      <div className="flex gap-3 flex-wrap">
        <label>
          <Building2 />
          <select
            aria-label="Company"
            value={company}
            onChange={(e) => {
              const c = e.target.value;
              const periods = list.find((x) => x.company === c)!.quarters;
              select(c, periods.includes(quarter) ? quarter : periods[0]);
            }}
          >
            {list.map((c) => (
              <option key={c.company} value={c.company}>
                {name(c.company)}
              </option>
            ))}
          </select>
          <ChevronDown />
        </label>
        <label>
          <CalendarDays />
          <select
            aria-label="Call quarter"
            value={quarter}
            onChange={(e) => select(company, e.target.value)}
          >
            {qs.map((q) => (
              <option key={q} value={q}>
                {period(q)}
              </option>
            ))}
          </select>
          <ChevronDown />
        </label>
      </div>
    </header>
  );
}
const groups = ["Claims found", "Met or exceeded", "Missed", "Open or unclear"];
function SummaryCards({
  s,
  filter,
  set,
}: {
  s: Summary;
  filter: number;
  set: (x: number) => void;
}) {
  return (
    <div className="stats">
      {[s.total, s.Met + s.Exceeded, s.Missed, s.Pending + s.Cant_verify].map(
        (v, i) => {
          const Icon = [FileText, Check, X, Clock3][i];
          return (
            <button
              key={i}
              aria-pressed={filter === i}
              onClick={() => set(filter === i ? 0 : i)}
              className={"panel stat tone" + i}
            >
              <Waves />
              <span>
                <Icon />
              </span>
              <div>
                {groups[i]}
                <strong>{v}</strong>
              </div>
            </button>
          );
        },
      )}
    </div>
  );
}
function ClaimCard({ c }: { c: PromiseCard }) {
  const Icon = c.metric.includes("growth")
    ? ChartNoAxesColumnIncreasing
    : c.metric.includes("margin")
      ? Layers
      : TrendingUp;
  const Badge =
    (
      {
        Exceeded: ArrowUpRight,
        Met: Check,
        Missed: X,
        Pending: Clock3,
      } as Record<string, typeof Check>
    )[c.verdict] ?? CircleSlash;
  const fmt = (x: number | null) =>
    x === null ? "—" : c.unit === "%" ? x + "%" : "$" + x + "m";
  const lo = c.low ?? c.high ?? 0,
    hi = c.high ?? lo;
  const target =
    c.comparison === "range"
      ? lo + "–" + fmt(hi)
      : (
          { at_most: "≤ ", at_least: "≥ ", approx: "≈ " } as Record<
            string,
            string
          >
        )[c.comparison] + fmt(lo);
  const min = Math.min(lo, c.actual_value ?? 0, 0),
    max = Math.max(hi, c.actual_value ?? 0, 0),
    pad = (max - min || 1) * 0.13;
  const leftPad = min < 0 ? pad : 0;
  const pos = (x: number) =>
    (100 * (x - min + leftPad)) / (max - min + leftPad + pad);
  return (
    <article className="panel">
      <div className="symbol">
        <Icon />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex justify-between items-start gap-2">
          <h2>{metrics[c.metric] ?? name(c.metric)}</h2>
          <span className={"badge " + c.verdict}>
            <Badge />
            {c.verdict === "Cant_verify" ? "Can’t verify" : c.verdict}
          </span>
        </div>
        <blockquote>“{c.quote}”</blockquote>
        <div className="values">
          <div>
            {c.actual_value !== null
              ? "Actual"
              : c.latest_quarter_period
                ? period(c.latest_quarter_period) + " only"
                : "Actual"}
            <b>{fmt(c.actual_value ?? c.latest_quarter_value)}</b>
          </div>
          <div>
            {c.period ? period(c.period) + " " : ""}Target<b>{target}</b>
          </div>
        </div>
        {c.actual_value !== null ? (
          <div
            className="track"
            aria-label="Blue bar shows the actual. Markers show target bounds."
          >
            <div
              style={{
                left: Math.min(pos(0), pos(c.actual_value)) + "%",
                width: Math.abs(pos(c.actual_value) - pos(0)) + "%",
              }}
            />
            <em
              style={{ left: pos(lo) + "%", width: pos(hi) - pos(lo) + "%" }}
            />
          </div>
        ) : (
          <p className="pending">
            {c.verdict === "Pending"
              ? "Waiting for " + c.period + " full-year results."
              : "No clear target period in this statement."}
          </p>
        )}
        <div className="meta">
          <span>{c.speaker}</span>
          <span>Call p.{c.page}</span>
          {c.fact_page && <span>Results p.{c.fact_page}</span>}
          {!c.reviewed && <span>Unreviewed</span>}
        </div>
        {c.alt_basis_value !== null && (
          <small>Adjusted margin {fmt(c.alt_basis_value)}</small>
        )}
        {c.mentions.length > 0 && (
          <details className="mentions">
            <summary>
              <ChevronRight size={15} />
              {c.mentions.length === 1
                ? "Also stated by " +
                  c.mentions[0].speaker +
                  " · p." +
                  c.mentions[0].page
                : c.mentions.length + " more mentions in this call"}
            </summary>
            {c.mentions.map((m) => (
              <div key={m.id}>
                <blockquote>“{m.quote}”</blockquote>
                <div className="meta">
                  <span>{m.speaker}</span>
                  <span>Call p.{m.page}</span>
                  {!m.reviewed && <span>Unreviewed</span>}
                </div>
              </div>
            ))}
          </details>
        )}
      </div>
    </article>
  );
}
type Message = { text: string; mine?: boolean; sources?: Source[] };
function ChatPanel({ company, quarter }: { company: string; quarter: string }) {
  const [open, toggle] = useState(false);
  const launcher = useRef<HTMLButtonElement>(null);
  const question = useRef<HTMLInputElement>(null);
  function close() {
    toggle(false);
    launcher.current?.focus({ preventScroll: true });
  }
  useEffect(() => {
    if (!open) return;
    question.current?.focus({ preventScroll: true });
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") close();
    }
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [open]);
  const [messages, update] = useState<Message[]>([]),
    [input, edit] = useState(""),
    [loading, set] = useState(false),
    [slow, delay] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (messages.length && scroll.current)
      scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [messages, loading, slow]);
  async function send(q: string) {
    if (!q.trim() || loading) return;
    edit("");
    set(true);
    update((m) => [...m, { text: q, mine: true }]);
    const timer = setTimeout(() => delay(true), 8000);
    try {
      const r = await api<Reply>("chat", { company, quarter, question: q });
      update((m) => [...m, { text: r.answer, sources: r.sources }]);
    } catch (e) {
      update((m) => [...m, { text: (e as Error).message }]);
    } finally {
      clearTimeout(timer);
      delay(false);
      set(false);
    }
  }
  return (
    <>
      <button
        ref={launcher}
        className="iris-launch"
        aria-expanded={open}
        aria-controls="iris-panel"
        tabIndex={open ? -1 : 0}
        onClick={() => toggle(true)}
      >
        <Sparkles size={23} /> Ask Iris
      </button>
      <section
        id="iris-panel"
        className="chat panel"
        aria-label="Iris call analyst"
        aria-hidden={!open}
        ref={(node) => {
          if (node) node.inert = !open;
        }}
      >
        <div className="sky">
          <Waves />
          <div className="star">
            <Sparkles size={35} />
          </div>
          <div>
            <small>CALLSCOPE AI ANALYST</small>
            <h2>Iris</h2>
          </div>
          <button
            className="minimize"
            aria-label="Minimize Iris"
            onClick={close}
          >
            <ChevronDown />
          </button>
        </div>
        <div className="conversation" ref={scroll} aria-live="polite">
          <div className="intro">
            I’m Iris, your earnings call analyst. Ask about guidance, results or
            outlook for {name(company)}. I’ll cite the {period(quarter)}{" "}
            transcript.
          </div>
          {!messages.length && (
            <>
              <h3>Explore this call</h3>
              {[
                company === "infosys"
                  ? "What is the revenue growth guidance?"
                  : "What is the outlook for demand?",
                company === "infosys"
                  ? "What did management say about operating margins?"
                  : "What did management say about PBDIT margins?",
                "What risks did management discuss?",
              ].map((q) => (
                <button key={q} className="suggest" onClick={() => send(q)}>
                  {q}
                  <ChevronRight size={18} />
                </button>
              ))}
            </>
          )}
          {messages.map((m, i) => (
            <div key={i} className={"message " + (m.mine ? "mine" : "")}>
              <span>{m.mine ? <UserRound /> : <Sparkles />}</span>
              <div>
                {m.text}
                {m.sources?.map((s, j) => (
                  <details key={j}>
                    <summary>
                      <FileText size={14} />
                      {s.quarter.split("_")[1]} call, p.{s.page_start}
                      {s.page_end !== s.page_start ? "–" + s.page_end : ""}
                    </summary>
                    <b>{s.speaker}</b>
                    <p>{s.text}</p>
                  </details>
                ))}
              </div>
            </div>
          ))}
          {loading && (
            <p role="status">
              {slow ? "Still checking the transcript…" : "Reading the call…"}
            </p>
          )}
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <input
            ref={question}
            aria-label="Ask Iris"
            placeholder="Ask Iris about this call…"
            maxLength={600}
            value={input}
            onChange={(e) => edit(e.target.value)}
          />
          <button
            aria-label="Send question"
            disabled={loading || !input.trim()}
          >
            <Send size={21} />
          </button>
        </form>
      </section>
    </>
  );
}
function Evaluation() {
  return (
    <>
      <header>
        <div>
          <h1>Evaluation</h1>
          <p>Saved project benchmarks</p>
        </div>
      </header>
      <div className="evaluation">
        {[
          [
            "Retrieval",
            "90%",
            "Hit at 3",
            "An expected reference appeared in the first three hybrid search results for 9 of 10 questions. Precision at 1 was 50%.",
          ],
          [
            "Claim extraction",
            "82.4%",
            "Exact quote F1",
            "14 of 17 predictions matched the exact quote. All 17 matched with unique quote containment on the prompt development set.",
          ],
          [
            "Verdict checker",
            "100%",
            "Verdict accuracy",
            "21 of 21 verdicts matched the reference labels, including 8 pending and 5 unclear claims.",
          ],
        ].map(([title, value, label, text]) => (
          <section key={title} className="panel">
            <h2>{title}</h2>
            <strong>{value}</strong>
            <b>{label}</b>
            <p>{text}</p>
          </section>
        ))}
      </div>
      <p className="mt-6">
        These small samples measure different tasks. The retrieval benchmark
        covers hybrid search, not Iris answer quality.
      </p>
    </>
  );
}
function Dashboard({ company, quarter }: { company: string; quarter: string }) {
  const [data, set] = useState<ReturnType<typeof groupPromises>>(),
    [filter, choose] = useState(0),
    [error, fail] = useState(false);
  useEffect(() => {
    const qs = "?company=" + company + "&quarter=" + quarter;
    api<Card[]>("claims" + qs)
      .then(groupPromises)
      .then(set)
      .catch(() => fail(true));
  }, [company, quarter]);
  const cards = data?.cards.filter(
    (c) =>
      !filter ||
      [[], ["Met", "Exceeded"], ["Missed"], ["Pending", "Cant_verify"]][
        filter
      ].includes(c.verdict),
  );
  return (
    <div className="dashboard">
      <main>
        {data ? (
          <>
            <SummaryCards s={data.summary} filter={filter} set={choose} />
            {cards?.length ? (
              cards.map((c) => <ClaimCard key={c.id} c={c} />)
            ) : (
              <div className="panel notice">
                No claims in this group.{" "}
                <button onClick={() => choose(0)}>Show all</button>
              </div>
            )}
          </>
        ) : (
          <Notice error={error} />
        )}
      </main>
      <ChatPanel company={company} quarter={quarter} />
    </div>
  );
}
function Notice({ error }: { error: boolean }) {
  const [slow, set] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => set(true), 1800);
    return () => clearTimeout(t);
  }, []);
  return (
    <div className="panel notice" role="status">
      {error ? (
        <>
          Unable to load the call.{" "}
          <button onClick={() => location.reload()}>Retry</button>
        </>
      ) : slow ? (
        "Waking the server, about 60 seconds…"
      ) : (
        "Loading calls…"
      )}
    </div>
  );
}
function App() {
  const [list, set] = useState<Company[]>(),
    [company, pick] = useState("infosys"),
    [quarter, change] = useState("FY26_Q1"),
    [evaluation, show] = useState(false),
    [error, fail] = useState(false);
  useEffect(() => {
    api<Company[]>("companies")
      .then((data) => {
        const first = data.find((c) => c.company === "infosys") ?? data[0];
        if (first) {
          pick(first.company);
          change(first.quarters[0]);
        }
        set(data);
      })
      .catch(() => fail(true));
  }, []);
  return (
    <div className="shell">
      <Sidebar evaluation={evaluation} set={show} />
      <div className="workspace">
        {evaluation ? (
          <Evaluation />
        ) : !list ? (
          <Notice error={error} />
        ) : !list.length ? (
          <div className="panel notice">No calls are available yet.</div>
        ) : (
          <>
            <Header
              list={list}
              company={company}
              quarter={quarter}
              select={(c, q) => {
                pick(c);
                change(q);
              }}
            />
            <Dashboard
              key={company + quarter}
              company={company}
              quarter={quarter}
            />
          </>
        )}
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
