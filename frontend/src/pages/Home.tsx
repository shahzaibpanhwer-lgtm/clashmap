import { AnimatePresence, motion, useInView } from "motion/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { HeroMap } from "../components/HeroMap";
import { Specimen } from "../components/Specimen";
import { button, CountUp, cx, EASE } from "../components/ui";
import { navigate } from "../hooks";
import { ACCEPTED_EXTENSIONS, checkUploads, STAGE_LABEL, STAGE_ROLE, STAGES, TYPE_HELP } from "../logic";
import type { AnalysisSummary, SampleInfo } from "../types";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const pretty = (topic: string) => topic.replace(/_/g, " ");

function SampleActions() {
  const [samples, setSamples] = useState<SampleInfo[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.samples().then(setSamples, (e) => setError(message(e)));
  }, []);

  const sample = samples?.[0];

  async function run(mode: "live" | "replay") {
    if (!sample) return;
    setBusy(mode);
    setError(null);
    try {
      const accepted = await api.runSample(sample.topic, mode);
      navigate(`/a/${accepted.analysis_id}`);
    } catch (e) {
      setError(message(e));
      setBusy(null);
    }
  }

  return (
    <div>
      <div className="flex flex-wrap gap-3">
        {sample?.replay_available && (
          <button type="button" disabled={busy !== null} onClick={() => run("replay")} className={button.primary}>
            {busy === "replay" ? "Starting" : "Watch the recorded run"}
          </button>
        )}
        <button type="button" disabled={!sample || busy !== null} onClick={() => run("live")} className={button.secondary}>
          {busy === "live" ? "Starting" : "Run it live"}
        </button>
      </div>
      <p className="mt-3 text-[13px] text-pencil">
        {sample
          ? `Sample set: ${pretty(sample.topic)}, three outlook reports. The recording replays a real run in about 12 seconds; a live run calls Gemini and takes 1 to 7 minutes.`
          : !error && "Loading the sample set"}
      </p>
      {error && <p className="mt-2 text-[14px] font-semibold text-clash">{error}</p>}
    </div>
  );
}

function Upload() {
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  function choose(list: FileList | null) {
    if (!list) return;
    const picked = Array.from(list);
    setFiles(picked);
    setError(checkUploads(picked));
  }

  async function submit() {
    const problem = checkUploads(files);
    if (problem) return setError(problem);
    setBusy(true);
    setError(null);
    try {
      const accepted = await api.upload(files);
      navigate(`/a/${accepted.analysis_id}`);
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }

  return (
    <div>
      <h3 className="text-[20px] font-bold tracking-[-0.02em]">Upload documents</h3>
      <p className="mt-1 text-[15px] text-pencil">Two to four documents on one topic. PDF, Markdown, text or JSON, up to 10 MB each.</p>
      <label
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          choose(e.dataTransfer.files);
        }}
        className={cx(
          "mt-5 flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-4 py-10 text-center transition-all duration-200",
          dragging ? "scale-[1.01] border-brand bg-mark/25" : "border-ink/20 hover:border-ink/50 hover:bg-wash",
        )}
      >
        <span className="text-[16px] font-bold">Drop files here, or choose them</span>
        <span className="mt-1 text-[13px] text-pencil">{ACCEPTED_EXTENSIONS.join("  ")}</span>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPTED_EXTENSIONS.join(",")}
          className="sr-only"
          onChange={(e) => choose(e.target.files)}
        />
      </label>
      <AnimatePresence initial={false}>
        {files.length > 0 && (
          <motion.ul
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.3, ease: EASE }}
            className="overflow-hidden"
          >
            {files.map((f) => (
              <li key={f.name} className="flex justify-between gap-3 border-b border-rule py-2 text-[14px] first:mt-3">
                <span className="truncate font-semibold">{f.name}</span>
                <span className="shrink-0 text-pencil tabular-nums">{(f.size / 1024).toFixed(0)} KB</span>
              </li>
            ))}
          </motion.ul>
        )}
      </AnimatePresence>
      {error && <p className="mt-3 text-[14px] font-semibold text-clash">{error}</p>}
      <div className="mt-5 flex items-center gap-4">
        <button type="button" disabled={busy || files.length === 0 || error !== null} onClick={submit} className={button.primary}>
          {busy ? "Uploading" : "Analyse"}
        </button>
        {files.length > 0 && !busy && (
          <button
            type="button"
            onClick={() => {
              setFiles([]);
              setError(null);
              if (input.current) input.current.value = "";
            }}
            className={button.quiet}
          >
            Clear
          </button>
        )}
      </div>
    </div>
  );
}

const STATUS_WORD = { COMPLETE: "Complete", FAILED: "Failed", RUNNING: "Running", PENDING: "Starting" } as const;

function Recent() {
  const [items, setItems] = useState<AnalysisSummary[] | null>(null);
  useEffect(() => {
    api.list(5).then(setItems, () => setItems([]));
  }, []);
  return (
    <div>
      <h3 className="text-[20px] font-bold tracking-[-0.02em]">Recent analyses</h3>
      {items && items.length === 0 && <p className="mt-3 text-[15px] text-pencil">None yet. Start with the sample set at the top of the page.</p>}
      <ul className="mt-4">
        {items?.map((a, i) => (
          <motion.li
            key={a.analysis_id}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.35, delay: i * 0.04 }}
          >
            <button
              type="button"
              onClick={() => navigate(`/a/${a.analysis_id}`)}
              className="grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-4 border-b border-rule py-3 text-left transition hover:bg-wash sm:px-2"
            >
              <span className="min-w-0">
                <span className="block truncate text-[15px] font-bold capitalize">
                  {a.topic ? pretty(a.topic) : a.sources.join(", ") || "Upload"}
                </span>
                <span className="block text-[13px] text-pencil">
                  {new Date(a.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                  {a.mode === "replay" && ", replay"}
                </span>
              </span>
              <span className="text-right text-[13px]">
                <span className={cx("block font-bold", a.status === "FAILED" && "text-clash")}>{STATUS_WORD[a.status]}</span>
                {a.status === "COMPLETE" && (
                  <span className="block text-pencil tabular-nums">
                    <span className="font-bold text-clash">{a.counts.contradictions ?? 0}</span> clashes,{" "}
                    <span className="font-bold text-steel">{a.counts.explained ?? 0}</span> explained
                  </span>
                )}
              </span>
            </button>
          </motion.li>
        ))}
      </ul>
    </div>
  );
}

/** Settles in fast, never overshoots: for things arriving on scroll. */
const ARRIVE = [0.16, 1, 0.3, 1] as const;

/** Rises 20px into place the first time it scrolls into view. */
function Reveal({ children, delay = 0, className }: { children: ReactNode; delay?: number; className?: string }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-60px" }}
      transition={{ duration: 0.6, ease: ARRIVE, delay }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="text-[13px] font-bold uppercase tracking-[0.1em] text-brand">{children}</p>;
}

function Heading({ eyebrow, title, sub }: { eyebrow: string; title: string; sub?: string }) {
  return (
    <Reveal className="max-w-[46rem]">
      <Eyebrow>{eyebrow}</Eyebrow>
      <h2 className="mt-2 text-[clamp(26px,3.2vw,38px)] font-extrabold leading-[1.1] tracking-[-0.03em]">{title}</h2>
      {sub && <p className="mt-3 text-[17px] leading-relaxed text-pencil">{sub}</p>}
    </Reveal>
  );
}

/** "truly disagree", underlined with the logo's red arc as the page opens. */
function Underlined({ children }: { children: ReactNode }) {
  return (
    <span className="relative inline-block">
      {children}
      <svg viewBox="0 0 200 16" preserveAspectRatio="none" className="absolute -bottom-[0.12em] left-0 h-[0.26em] w-full overflow-visible" aria-hidden>
        <motion.path
          d="M 3 13 C 40 2, 160 2, 197 13"
          fill="none"
          stroke="var(--color-clash)"
          strokeWidth={4}
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
          initial={{ pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ duration: 0.9, delay: 0.35, ease: ARRIVE }}
        />
      </svg>
    </span>
  );
}

function Hero() {
  return (
    <section className="relative isolate">
      <div className="pointer-events-none absolute inset-x-[-10%] -top-14 bottom-[-4rem] -z-10 overflow-hidden" aria-hidden>
        <div className="hero-grid absolute inset-0" />
        <div className="absolute right-[6%] top-[8%] h-[340px] w-[340px] rounded-full bg-brand/15 blur-[90px]" />
        <div className="absolute right-[30%] top-[45%] h-[220px] w-[220px] rounded-full bg-clash/10 blur-[80px]" />
      </div>
      <div className="grid items-center gap-x-14 gap-y-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
        <div>
          <p className="inline-flex items-center gap-2 rounded-full border border-brand/25 bg-paper/80 px-3 py-1 text-[13px] font-semibold text-brand backdrop-blur">
            <span className="h-1.5 w-1.5 rounded-full bg-brand" />
            Six Gemini agents · one of them checks the others
          </p>
          <h1 className="mt-5 text-balance text-[clamp(40px,5vw,62px)] font-extrabold leading-[1.04] tracking-[-0.04em]">
            See where your sources <Underlined>truly disagree.</Underlined>
          </h1>
          <p className="mt-6 max-w-[54ch] text-[17px] leading-relaxed text-ink/75">
            Give ClashMap two to four reports on one topic. Agents pull out every claim, line the claims up across
            sources and flag the clashes. Then a verifier re-checks each one, so an update over time, a stated
            condition or a change of units is never called a contradiction. Every finding shows the exact sentence
            from each source.
          </p>
          <div className="mt-8">
            <SampleActions />
          </div>
        </div>
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, ease: ARRIVE, delay: 0.15 }}
        >
          <HeroMap />
        </motion.div>
      </div>
    </section>
  );
}

/** A figure that counts up from zero the first time it is seen. */
function SeenCount({ value, className }: { value: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const seen = useInView(ref, { once: true, margin: "-40px" });
  return (
    <span ref={ref}>
      <CountUp value={seen ? value : 0} className={className} />
    </span>
  );
}

const RESULTS = [
  { value: 100, suffix: "%", label: "Precision", note: "80% before the verifier ran", tone: "text-brand" },
  { value: 100, suffix: "%", label: "Recall", note: "All 4 true contradictions found", tone: "text-brand" },
  { value: 3, suffix: " / 3", label: "Traps caught", note: "An update, a condition, a unit change", tone: "text-steel" },
  { value: 0, suffix: "", label: "False alarms", note: "After the verifier, down from 1", tone: "text-agree" },
];

function Results() {
  return (
    <section>
      <Reveal>
        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-rule bg-rule lg:grid-cols-4">
          {RESULTS.map((r) => (
            <div key={r.label} className="bg-paper p-4 sm:p-6">
              <p className={cx("text-[clamp(32px,4vw,44px)] font-extrabold leading-none tracking-[-0.04em]", r.tone)}>
                <SeenCount value={r.value} />
                {r.suffix}
              </p>
              <p className="mt-3 text-[15px] font-bold">{r.label}</p>
              <p className="mt-0.5 text-[14px] text-pencil">{r.note}</p>
            </div>
          ))}
        </div>
      </Reveal>
      <p className="mt-3 text-[13px] text-pencil">
        Latest live run on our labelled gold test set: three reports with 4 planted contradictions and 3 traps,
        answer key written before any agent existed.
      </p>
    </section>
  );
}

function HowItWorks() {
  return (
    <section className="space-y-10">
      <Heading
        eyebrow="How it works"
        title="Six agents, each with one job"
        sub="Each agent's output is the next one's input, and every step is logged with its model, calls and time, so you can see how a finding was reached."
      />
      <div className="relative">
        <motion.div
          className="absolute left-0 right-0 top-[19px] hidden h-[2px] origin-left bg-brand/25 lg:block"
          initial={{ scaleX: 0 }}
          whileInView={{ scaleX: 1 }}
          viewport={{ once: true, margin: "-80px" }}
          transition={{ duration: 1.1, ease: ARRIVE }}
          aria-hidden
        />
        <ol className="relative grid gap-x-6 gap-y-8 sm:grid-cols-2 lg:grid-cols-6">
          {STAGES.map((a, i) => {
            const key = a === "verifier";
            return (
              <Reveal key={a} delay={0.1 + i * 0.075}>
                <li className="list-none">
                  <span className="flex items-center gap-2">
                    <span
                      className={cx(
                        "flex h-10 w-10 shrink-0 items-center justify-center rounded-full border-2 text-[15px] font-extrabold",
                        key ? "border-brand bg-brand text-paper" : "border-brand/40 bg-paper text-brand",
                      )}
                    >
                      {i + 1}
                    </span>
                    {key && (
                      <span className="relative whitespace-nowrap rounded-full bg-paper px-2 py-0.5 text-[11px] font-bold uppercase tracking-[0.06em] text-brand ring-1 ring-brand/30">
                        The difference
                      </span>
                    )}
                  </span>
                  <p className="mt-4 text-[17px] font-bold">{STAGE_LABEL[a]}</p>
                  <p className="mt-1 text-[15px] leading-snug text-pencil">{STAGE_ROLE[a]}</p>
                </li>
              </Reveal>
            );
          })}
        </ol>
      </div>
    </section>
  );
}

const TYPE_TONE: Record<string, string> = {
  DIRECT: "border-clash text-clash",
  NUMERIC: "border-clash text-clash",
  TEMPORAL: "border-steel text-steel",
  CONDITIONAL: "border-steel text-steel",
};

function WhyNotAChatbot() {
  const cards = [
    {
      title: "A second agent that says no",
      body: "A chatbot reports every difference it finds. ClashMap's verifier re-reads both passages and overrules a clash that is really an update, a stated condition or the same figure in other units.",
      foot: <span className="text-[14px] font-semibold text-steel">On the test set: 3 of 3 traps overruled</span>,
    },
    {
      title: "Every contradiction has a kind",
      body: "Each clash is named, so you know what to do about it.",
      foot: (
        <span className="flex flex-wrap gap-2">
          {Object.keys(TYPE_HELP).map((t) => (
            <span key={t} title={TYPE_HELP[t]} className={cx("rounded-md border-[1.5px] px-2 py-0.5 text-[12px] font-bold", TYPE_TONE[t])}>
              {t.charAt(0) + t.slice(1).toLowerCase()}
            </span>
          ))}
        </span>
      ),
    },
    {
      title: "Evidence you can check",
      body: "Every finding quotes each source word for word, with its paragraph and character position, side by side. Nothing to take on trust.",
      foot: <mark className="quote w-fit text-[14px] font-semibold" style={{ animation: "none" }}>Paragraph 3, characters 287–370</mark>,
    },
  ];
  return (
    <section className="space-y-10">
      <Heading eyebrow="Why not just ask a chatbot?" title="Built to be checked, not just believed" />
      <div className="grid gap-5 md:grid-cols-3">
        {cards.map((c, i) => (
          <Reveal key={c.title} delay={i * 0.075}>
            <div className="flex h-full flex-col rounded-2xl border border-rule bg-paper p-6 transition duration-300 hover:-translate-y-1 hover:border-brand/40 hover:shadow-[0_18px_40px_-24px_rgba(11,110,114,0.45)]">
              <p className="text-[19px] font-bold tracking-[-0.01em]">{c.title}</p>
              <p className="mt-2 flex-1 text-[15px] leading-relaxed text-pencil">{c.body}</p>
              <div className="mt-5">{c.foot}</div>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

function Evidence() {
  return (
    <section className="space-y-10">
      <Heading
        eyebrow="Evidence first"
        title="Every finding is pinned to the sentences it came from"
        sub="Two real passages from the sample set: first a clash the verifier confirms, then one it explains away."
      />
      <Reveal>
        <div className="rounded-3xl border border-rule bg-paper p-4 sm:p-8">
          <Specimen />
        </div>
      </Reveal>
    </section>
  );
}

function TryIt() {
  return (
    <section className="space-y-10">
      <Heading eyebrow="Try it" title="Compare your own reports" />
      <div className="grid gap-5 lg:grid-cols-2">
        <Reveal>
          <div className="h-full rounded-2xl border border-rule bg-paper p-6">
            <Upload />
          </div>
        </Reveal>
        <Reveal delay={0.075}>
          <div className="h-full rounded-2xl border border-rule bg-paper p-6">
            <Recent />
          </div>
        </Reveal>
      </div>
    </section>
  );
}

export function HomePage() {
  return (
    <div className="space-y-24 sm:space-y-28">
      <Hero />
      <Results />
      <HowItWorks />
      <Evidence />
      <WhyNotAChatbot />
      <TryIt />
    </div>
  );
}
