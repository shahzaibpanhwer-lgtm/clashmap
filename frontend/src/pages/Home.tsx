import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Specimen } from "../components/Specimen";
import { button, cx, EASE } from "../components/ui";
import { navigate } from "../hooks";
import { ACCEPTED_EXTENSIONS, checkUploads, TYPE_HELP } from "../logic";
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
      <h2 className="text-[24px] font-bold tracking-[-0.02em]">Compare your own documents</h2>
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
    api.list(8).then(setItems, () => setItems([]));
  }, []);
  return (
    <div>
      <h2 className="text-[24px] font-bold tracking-[-0.02em]">Recent analyses</h2>
      {items && items.length === 0 && <p className="mt-3 text-[15px] text-pencil">None yet. Start with the sample set above.</p>}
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

export function HomePage() {
  return (
    <div className="space-y-16">
      <section className="grid items-end gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        <motion.h1
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, ease: EASE }}
          className="max-w-[14ch] text-[clamp(38px,5.6vw,64px)] font-extrabold leading-[1.02] tracking-[-0.035em]"
        >
          See where your sources truly disagree.
        </motion.h1>
        <motion.div
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, ease: EASE, delay: 0.1 }}
          className="space-y-6"
        >
          <p className="max-w-[58ch] text-[17px] leading-relaxed text-ink/80">
            ClashMap reads two to four reports on one topic. Agents extract every claim, line the claims up across
            sources and flag clashes. Then a verifier checks each one, so a difference in timing, units or stated
            conditions is never reported as a contradiction. Every finding shows the exact passage from each source.
          </p>
          <SampleActions />
        </motion.div>
      </section>

      <motion.section
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.7, ease: EASE, delay: 0.2 }}
      >
        <Specimen />
      </motion.section>

      <section className="grid gap-x-16 gap-y-12 border-t border-ink pt-8 lg:grid-cols-2">
        <Upload />
        <Recent />
      </section>

      <section className="border-t border-ink pt-8">
        <h2 className="text-[24px] font-bold tracking-[-0.02em]">Four kinds of contradiction</h2>
        <p className="mt-1 text-[15px] text-pencil">The judge names the kind; the verifier decides whether it holds.</p>
        <div className="mt-6 grid gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(TYPE_HELP).map(([type, help], i) => (
            <motion.div
              key={type}
              initial={{ opacity: 0, y: 10 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.4, delay: i * 0.07 }}
              className="border-l-2 border-ink pl-4"
            >
              <p className="text-[16px] font-bold">{type.charAt(0) + type.slice(1).toLowerCase()}</p>
              <p className="mt-1 text-[15px] leading-relaxed text-pencil">{help}.</p>
            </motion.div>
          ))}
        </div>
      </section>
    </div>
  );
}
