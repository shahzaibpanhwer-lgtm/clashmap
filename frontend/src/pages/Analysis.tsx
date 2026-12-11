import { AnimatePresence, motion } from "motion/react";
import { useCallback, useMemo, useState, type ReactNode } from "react";
import { MapDrawing, prettyDate, Swatch } from "../components/ClashMap";
import { AskPanel } from "../components/AskPanel";
import { CheckPanel } from "../components/CheckPanel";
import { Clashes, type ClashView } from "../components/Clashes";
import { ExportActions } from "../components/ExportActions";
import { FindingList, TraceTable } from "../components/Lists";
import { Matrix } from "../components/Matrix";
import { Pipeline } from "../components/Pipeline";
import { Summary } from "../components/Report";
import { button, CountUp, cx, EASE, Spinner } from "../components/ui";
import { OpenFinding } from "../components/workspace";
import { goTo, navigate, useAnalysis } from "../hooks";
import {
  bucketFindings,
  formatDuration,
  runTotals,
  headlineFor,
  isTerminal,
  sourceName,
  STAGE_LABEL,
  STAGE_ROLE,
  STAGES,
  TYPE_HELP,
  verdictOf,
  verifierHeadline,
  type ArcState,
} from "../logic";
import type { AnalysisResult, Finding, MatrixVerdict } from "../types";

/*
 * The analysis as an analyst's workspace: a sidebar of sections with their
 * counts, headline figures across the top, and one section at a time below,
 * so a judge never has to scroll through everything to find anything.
 * The section and selected finding live in the URL (#/a/<id>/<view>/<item>).
 */

type View = "overview" | "ask" | "check" | ClashView | "agreements" | "unique" | "matrix" | "agents";
const VIEWS: View[] = ["overview", "ask", "check", "contradictions", "explained", "rejected", "agreements", "unique", "matrix", "agents"];

const VIEW_FOR: Record<MatrixVerdict, View> = {
  contradiction: "contradictions",
  explained: "explained",
  rejected: "rejected",
  consensus: "agreements",
  unique: "unique",
};

const pretty = (topic: string) => topic.replace(/_/g, " ");

export function AnalysisPage({ id, view: rawView, item }: { id: string; view: string | null; item: string | null }) {
  const { result, documents, error } = useAnalysis(id);
  const claims = useMemo(() => new Map((result?.claims ?? []).map((c) => [c.claim_id, c])), [result?.claims]);
  const findingsById = useMemo(() => new Map((result?.findings ?? []).map((f) => [f.finding_id, f])), [result?.findings]);
  const [focus, setFocus] = useState<ArcState | null>(null);

  const view: View = VIEWS.includes(rawView as View) ? (rawView as View) : "overview";
  const open = useCallback(
    (findingId: string) => {
      const f = findingsById.get(findingId);
      if (f) goTo(id, VIEW_FOR[verdictOf(f)], findingId);
    },
    [findingsById, id],
  );

  if (!result) {
    return error ? (
      <div className="py-16">
        <p className="text-[24px] font-bold">{error}</p>
        <button type="button" onClick={() => navigate("/")} className={`${button.secondary} mt-6`}>
          Back to the start
        </button>
      </div>
    ) : (
      <div className="flex items-center gap-3 py-16 text-pencil">
        <Spinner /> Loading the analysis
      </div>
    );
  }

  const buckets = bucketFindings(result.findings);
  const verifier = verifierHeadline(result);
  const judged = result.trace.some((s) => s.agent === "judge" && s.status === "OK");
  const headline = headlineFor(result);
  const metas = result.documents;
  const twoPlus = result.matrix.filter((r) => r.verdict !== "unique").length;

  const nav: { view: View; label: string; count?: number; tone?: string }[] = [
    { view: "overview", label: "Overview" },
    { view: "contradictions", label: verifier.ran ? "Contradictions" : "Candidates", count: buckets.contradictions.length, tone: "text-clash" },
    { view: "explained", label: "Explained", count: buckets.explained.length, tone: "text-steel" },
    { view: "rejected", label: "Rejected", count: buckets.rejected.length },
    { view: "agreements", label: "Agreements", count: buckets.consensus.length },
    { view: "unique", label: "One source only", count: buckets.unique.length },
    { view: "matrix", label: "Who says what", count: result.matrix.length },
    { view: "agents", label: "Agents & trace", count: result.trace.length || undefined },
    { view: "ask", label: "Ask the sources" },
    { view: "check", label: "Check an AI answer" },
  ];

  const kpis: { view: View; state: ArcState; value: number; label: string; tone: string; card: string }[] = [
    {
      view: "contradictions",
      state: verifier.ran || !judged ? "clash" : "checking",
      value: buckets.contradictions.length,
      label: verifier.ran ? "Genuine contradictions" : "Candidates being checked",
      tone: "text-clash",
      card: "border-clash/30 bg-[color-mix(in_srgb,var(--color-clash)_7%,var(--color-paper))]",
    },
    { view: "explained", state: "explained", value: buckets.explained.length, label: "Explained by timing or conditions", tone: "text-steel", card: "border-steel/30 bg-[color-mix(in_srgb,var(--color-steel)_7%,var(--color-paper))]" },
    { view: "rejected", state: "rejected", value: buckets.rejected.length, label: "Rejected as false alarms", tone: "text-pencil", card: "border-rule bg-paper" },
    { view: "agreements", state: "agree", value: buckets.consensus.length, label: "Points of agreement", tone: "text-agree", card: "border-agree/30 bg-[color-mix(in_srgb,var(--color-agree)_7%,var(--color-paper))]" },
  ];

  return (
    <OpenFinding.Provider value={open}>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[236px_minmax(0,1fr)] lg:gap-8">
        {/* Sidebar on a laptop; a scrolling tab strip on a phone. */}
        <aside className="min-w-0 lg:sticky lg:top-6 lg:self-start">
          <Status result={result} />
          <nav
            aria-label="Sections"
            className="-mx-4 mt-4 flex gap-1 overflow-x-auto px-4 pb-1 lg:mx-0 lg:mt-6 lg:flex-col lg:overflow-visible lg:px-0"
          >
            {nav.map((n) => {
              const active = n.view === view;
              return (
                <button
                  key={n.view}
                  type="button"
                  onClick={() => goTo(id, n.view)}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "relative flex shrink-0 items-center gap-3 rounded-lg px-3 py-2 text-left text-[14px] font-semibold transition",
                    active ? "text-paper" : "text-ink hover:bg-paper",
                  )}
                >
                  {active && (
                    <motion.span layoutId="nav-active" className="absolute inset-0 rounded-lg bg-brand" transition={{ duration: 0.3, ease: EASE }} />
                  )}
                  <span className="relative flex items-center gap-2 whitespace-nowrap">
                    {n.view === "ask" && <AskIcon className={cx("h-4 w-4", !active && "text-brand")} />}
                    {n.view === "check" && <CheckIcon className={cx("h-4 w-4", !active && "text-brand")} />}
                    {n.label}
                  </span>
                  {n.count !== undefined && (
                    <span className={cx("relative ml-auto tabular-nums", active ? "text-paper/70" : n.tone ?? "text-faint")}>{n.count}</span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="mt-8 hidden space-y-3 lg:block">
            <p className="px-3 text-[12px] font-bold uppercase tracking-[0.08em] text-faint">Sources</p>
            {metas.map((m) => (
              <div key={m.doc_id} className="px-3">
                <p className="text-[13px] font-semibold leading-snug">{sourceName(m)}</p>
                <p className="text-[12px] text-pencil">
                  {prettyDate(m.published)} · {m.paragraph_count} paragraph{m.paragraph_count === 1 ? "" : "s"}
                </p>
              </div>
            ))}
          </div>

          <div className="mt-8 hidden space-y-2 px-3 lg:block">
            <p className="text-[12px] font-bold uppercase tracking-[0.08em] text-faint">Types</p>
            {Object.entries(TYPE_HELP).map(([type, help]) => (
              <p key={type} className="text-[12px] leading-snug text-pencil">
                <span className="font-bold text-ink">{type.charAt(0) + type.slice(1).toLowerCase()}</span> · {help}
              </p>
            ))}
          </div>
        </aside>

        <div className="min-w-0 space-y-6">
          <header className="flex flex-wrap items-start justify-between gap-4">
            <motion.div key={headline.title} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: EASE }} className="min-w-0 flex-1 basis-[28rem]">
              <h1 className="text-[clamp(26px,3vw,36px)] font-extrabold leading-[1.1] tracking-[-0.03em]">{headline.title}</h1>
              <p className="mt-2 max-w-[70ch] text-[15px] leading-relaxed text-pencil">{headline.sub}</p>
            </motion.div>
            {result.status === "COMPLETE" && (
              <div className="flex flex-wrap gap-2">
                {view !== "ask" && (
                  <button
                    type="button"
                    onClick={() => goTo(id, "ask")}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-3 py-2 text-[13px] font-semibold text-paper transition hover:bg-brand/85 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
                  >
                    <AskIcon className="h-3.5 w-3.5" />
                    Ask the sources
                  </button>
                )}
                <ExportActions id={id} />
              </div>
            )}
          </header>

          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            {kpis.map((k) => (
              <button
                key={k.view}
                type="button"
                onClick={() => goTo(id, k.view)}
                onMouseEnter={() => setFocus(k.state)}
                onMouseLeave={() => setFocus(null)}
                onFocus={() => setFocus(k.state)}
                onBlur={() => setFocus(null)}
                className={cx(
                  "group rounded-2xl border p-4 text-left transition hover:-translate-y-0.5 hover:shadow-[0_6px_20px_-12px_rgba(16,20,24,0.35)]",
                  k.card,
                  view === k.view && "border-brand ring-1 ring-brand",
                )}
              >
                <span className="flex items-start justify-between gap-2">
                  <CountUp value={k.value} className={cx("text-[40px] font-extrabold leading-none tracking-[-0.03em]", k.tone, !k.value && "opacity-40")} />
                  <Swatch state={k.state} />
                </span>
                <span className="mt-2 block text-[13px] font-semibold leading-snug text-ink">{k.label}</span>
              </button>
            ))}
          </div>

          {error && <p className="text-[14px] text-clash">Connection trouble, retrying: {error}</p>}
          {result.status === "FAILED" && result.topic && (
            <p className="text-[15px]">
              A recorded run of this sample can be replayed from the{" "}
              <button type="button" className={button.quiet} onClick={() => navigate("/")}>start page</button>.
            </p>
          )}
          {result.warnings.length > 0 && (
            <ul className="space-y-1 rounded-2xl bg-mark/30 px-5 py-4 text-[14px]">
              {result.warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}

          <AnimatePresence mode="popLayout" initial={false}>
            <motion.div
              key={view}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.3, ease: EASE }}
            >
              {view === "overview" && (
                <div className="space-y-6">
                  <Card title="Agents" hint={running(result) ? "Each stage lights up as its agent works." : "Six stages, each its own agent."} action={<Link onClick={() => goTo(id, "agents")}>Trace</Link>}>
                    <Pipeline trace={result.trace} status={result.status} />
                  </Card>
                  <Card
                    title="Clash map"
                    hint="Sources on a time axis. Contradictions arc above, agreements below. Click an arc for its evidence."
                  >
                    <MapDrawing metas={metas} findings={result.findings} claims={claims} focus={focus} judged={judged} />
                    <Legend unique={buckets.unique.length} onUnique={() => goTo(id, "unique")} />
                  </Card>
                  {result.executive_summary ? (
                    <Card title="The brief" hint="Written last, from verified findings only.">
                      <Summary summary={result.executive_summary} takeaways={result.takeaways} findings={findingsById} />
                    </Card>
                  ) : null}
                </div>
              )}

              {(view === "contradictions" || view === "explained" || view === "rejected") && (
                <Clashes
                  view={view}
                  selectedId={item}
                  onSelect={(v, fid) => goTo(id, v, fid)}
                  buckets={buckets}
                  verifierRan={verifier.ran}
                  judged={judged}
                  claims={claims}
                  metas={metas}
                  documents={documents}
                />
              )}

              {view === "agreements" && (
                <Card title="Where the sources agree" count={buckets.consensus.length} hint="Two or more sources making the same claim. Open one for both quotes.">
                  {buckets.consensus.length ? (
                    <FindingList findings={buckets.consensus} claims={claims} metas={metas} documents={documents} openId={item} />
                  ) : (
                    <Empty>{judged ? "No agreements between these sources." : "Agreements appear once the judge has ruled."}</Empty>
                  )}
                </Card>
              )}

              {view === "unique" && (
                <UniqueBySource findings={buckets.unique} result={result} item={item} claims={claims} documents={documents} judged={judged} />
              )}

              {view === "matrix" && (
                <MatrixView result={result} claims={claims} twoPlus={twoPlus} />
              )}

              {view === "ask" && <AskPanel id={id} findings={result.findings} metas={metas} />}

              {view === "check" && <CheckPanel id={id} findings={result.findings} metas={metas} />}

              {view === "agents" && (
                <div className="space-y-6">
                  <RunStats trace={result.trace} />
                  <Card title="Agents" hint="Ingest, then five agents. Hover a finished stage for its details.">
                    <Pipeline trace={result.trace} status={result.status} />
                  </Card>
                  <Card title="What each agent does">
                    <ol className="grid gap-x-8 gap-y-4 sm:grid-cols-2 xl:grid-cols-3">
                      {STAGES.map((a, i) => (
                        <li key={a} className="grid grid-cols-[1.75rem_minmax(0,1fr)] gap-1">
                          <span className="text-[20px] font-extrabold leading-none text-faint tabular-nums">{i + 1}</span>
                          <span>
                            <span className="block text-[15px] font-bold">{STAGE_LABEL[a]}</span>
                            <span className="text-[14px] leading-snug text-pencil">{STAGE_ROLE[a]}</span>
                          </span>
                        </li>
                      ))}
                    </ol>
                  </Card>
                  {result.trace.length > 0 && (
                    <div className="rounded-2xl border border-rule bg-paper p-5 sm:p-6">
                      <TraceTable trace={result.trace} defaultOpen />
                    </div>
                  )}
                </div>
              )}
            </motion.div>
          </AnimatePresence>
        </div>
      </div>
    </OpenFinding.Provider>
  );
}

const running = (r: AnalysisResult) => !isTerminal(r.status);

function Status({ result }: { result: AnalysisResult }) {
  return (
    <div className="space-y-2 lg:px-3">
      <p className="flex items-center gap-2 text-[13px] font-bold">
        {running(result) ? (
          <>
            <Spinner className="h-3.5 w-3.5" /> {result.status === "PENDING" ? "Starting" : "Running"}
          </>
        ) : result.status === "FAILED" ? (
          <span className="text-clash">Failed</span>
        ) : (
          <>
            <span className="h-2 w-2 rounded-full bg-brand" /> Complete
          </>
        )}
        <span className="font-medium text-pencil">· {result.topic ? `Sample: ${pretty(result.topic)}` : "Your documents"}</span>
      </p>
      {result.mode === "replay" && (
        <p
          className="inline-block rounded-md border border-ink/70 px-2 py-0.5 text-[12px] font-semibold"
          title="A real, recorded pipeline run, replayed with compressed timing. Results are exactly as recorded."
        >
          Replay of recorded run {result.replay_of}
        </p>
      )}
    </div>
  );
}

function Card({
  title,
  count,
  hint,
  action,
  children,
}: {
  title: string;
  count?: number;
  hint?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-rule bg-paper p-5 sm:p-6">
      <div className="mb-5 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-[18px] font-bold tracking-[-0.01em]">
          {title}
          {count !== undefined && <span className="ml-2 font-semibold text-faint tabular-nums">{count}</span>}
        </h2>
        {hint && <p className="text-[13px] text-pencil">{hint}</p>}
        {action && <span className="ml-auto">{action}</span>}
      </div>
      {children}
    </section>
  );
}

function Link({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" onClick={onClick} className={button.quiet}>
      {children}
    </button>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="py-4 text-[15px] text-pencil">{children}</p>;
}

function Legend({ unique, onUnique }: { unique: number; onUnique: () => void }) {
  const items: [ArcState, string][] = [
    ["clash", "Genuine contradiction"],
    ["explained", "Explained"],
    ["rejected", "Rejected"],
    ["agree", "Agreement"],
  ];
  return (
    <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-rule pt-4 text-[13px] text-pencil">
      {items.map(([state, label]) => (
        <span key={state} className="inline-flex items-center gap-2">
          <Swatch state={state} /> {label}
        </span>
      ))}
      {unique > 0 && (
        <button type="button" onClick={onUnique} className="ml-auto font-semibold text-ink underline decoration-ink/25 underline-offset-4 hover:decoration-ink">
          {unique} point{unique === 1 ? "" : "s"} from one source only
        </button>
      )}
    </div>
  );
}

/** Single-source points, grouped by the source that makes them. */
function UniqueBySource({
  findings,
  result,
  item,
  claims,
  documents,
  judged,
}: {
  findings: Finding[];
  result: AnalysisResult;
  item: string | null;
  claims: Parameters<typeof FindingList>[0]["claims"];
  documents: Parameters<typeof FindingList>[0]["documents"];
  judged: boolean;
}) {
  const metas = result.documents;
  const bySource = metas
    .map((m) => ({ meta: m, items: findings.filter((f) => claims.get(f.claim_ids[0])?.doc_id === m.doc_id) }))
    .filter((g) => g.items.length > 0);
  if (!findings.length) {
    return (
      <Card title="Raised by one source only">
        <Empty>{judged ? "Every point was raised by more than one source." : "These appear once the judge has ruled."}</Empty>
      </Card>
    );
  }
  return (
    <div className="space-y-6">
      {bySource.map(({ meta, items }) => (
        <Card key={meta.doc_id} title={sourceName(meta)} count={items.length} hint={`Only this source says it · ${prettyDate(meta.published)}`}>
          <FindingList findings={items} claims={claims} metas={metas} documents={documents} openId={item} />
        </Card>
      ))}
    </div>
  );
}

/** The matrix, showing by default only subjects two or more sources discuss. */
function MatrixView({
  result,
  claims,
  twoPlus,
}: {
  result: AnalysisResult;
  claims: Parameters<typeof Matrix>[0]["claims"];
  twoPlus: number;
}) {
  const [all, setAll] = useState(twoPlus === 0);
  const rows = all ? result.matrix : result.matrix.filter((r) => r.verdict !== "unique");
  const single = result.matrix.length - twoPlus;
  return (
    <Card
      title="Who says what"
      count={rows.length}
      hint="Every subject against every source. Click a row for its evidence."
      action={
        single > 0 && twoPlus > 0 ? (
          <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] font-semibold">
            <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} className="accent-brand" />
            Include {single} single-source subject{single === 1 ? "" : "s"}
          </label>
        ) : undefined
      }
    >
      {rows.length ? <Matrix rows={rows} metas={result.documents} claims={claims} /> : <Empty>No subjects yet.</Empty>}
    </Card>
  );
}

/** The run in numbers, above the per-agent detail. */
function RunStats({ trace }: { trace: AnalysisResult["trace"] }) {
  const t = runTotals(trace);
  if (!trace.length) return null;
  const tiles: { value: string; label: string }[] = [
    { value: formatDuration(t.ms), label: "From upload to report" },
    { value: t.calls.toLocaleString(), label: "Gemini calls" },
    { value: t.tokens.toLocaleString(), label: "Tokens in and out" },
    { value: String(t.settledInPython), label: "Clashes settled in Python, no model" },
    { value: String(t.secondLooks), label: "Second looks the verifier asked for" },
    { value: String(t.selfCorrections), label: "Self-corrections" },
  ];
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-rule bg-rule sm:grid-cols-3 xl:grid-cols-6">
      {tiles.map((tile) => (
        <div key={tile.label} className="bg-paper px-4 py-3.5">
          <span className="block text-[22px] font-extrabold leading-tight tracking-[-0.02em] tabular-nums">{tile.value}</span>
          <span className="mt-0.5 block text-[12px] leading-snug text-pencil">{tile.label}</span>
        </div>
      ))}
    </div>
  );
}

function AskIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden>
      <path d="M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M6.5 6.2a1.5 1.5 0 1 1 2 1.4c-.4.2-.5.4-.5.8" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
    </svg>
  );
}

function CheckIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <path d="M2.5 3.5h7M2.5 6.5h5M2.5 9.5h3.5" />
      <circle cx="11" cy="10" r="3" />
      <path d="M13.2 12.2 15 14" />
    </svg>
  );
}
