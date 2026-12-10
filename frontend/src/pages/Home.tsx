import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Badge, Card, Spinner } from "../components/ui";
import { navigate } from "../hooks";
import { ACCEPTED_EXTENSIONS, checkUploads, TYPE_HELP } from "../logic";
import type { AnalysisSummary, SampleInfo } from "../types";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const pretty = (topic: string) => topic.replace(/_/g, " ");

function Samples() {
  const [samples, setSamples] = useState<SampleInfo[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.samples().then(setSamples, (e) => setError(message(e)));
  }, []);

  async function run(topic: string, mode: "live" | "replay") {
    setBusy(`${topic}:${mode}`);
    setError(null);
    try {
      const accepted = await api.runSample(topic, mode);
      navigate(`/a/${accepted.analysis_id}`);
    } catch (e) {
      setError(message(e));
      setBusy(null);
    }
  }

  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold tracking-tight">Try the sample set</h2>
      <p className="mt-1 text-sm text-slate-600">
        Three outlook reports on the same economy that disagree on figures, timing and conditions — and include
        traps that only look like contradictions.
      </p>
      {!samples && !error && <div className="mt-4 flex items-center gap-2 text-sm text-slate-500"><Spinner /> Loading…</div>}
      <div className="mt-4 space-y-3">
        {samples?.map((s) => (
          <div key={s.topic} className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 px-4 py-3">
            <span className="font-medium capitalize">{pretty(s.topic)}</span>
            <div className="ml-auto flex flex-wrap gap-2">
              {s.replay_available && (
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => run(s.topic, "replay")}
                  className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  title="Re-plays a real recorded run of the full pipeline with compressed timing"
                >
                  {busy === `${s.topic}:replay` ? "Starting…" : "Watch recorded run (~12 s)"}
                </button>
              )}
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => run(s.topic, "live")}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:bg-slate-50 disabled:opacity-50"
                title="Calls Gemini for every agent. Free-tier rate limits make this take a few minutes."
              >
                {busy === `${s.topic}:live` ? "Starting…" : "Run live (~3–5 min)"}
              </button>
            </div>
          </div>
        ))}
      </div>
      {error && <p className="mt-3 text-sm text-rose-700">{error}</p>}
    </Card>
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
    <Card className="p-5">
      <h2 className="text-lg font-semibold tracking-tight">Compare your own documents</h2>
      <p className="mt-1 text-sm text-slate-600">2–4 documents on one topic: PDF, Markdown, text or JSON, up to 10 MB each.</p>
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
        className={`mt-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-8 text-center text-sm transition ${
          dragging ? "border-indigo-400 bg-indigo-50" : "border-slate-300 hover:border-slate-400"
        }`}
      >
        <span className="font-medium text-slate-700">Drop files here or click to choose</span>
        <span className="mt-1 text-slate-500">{ACCEPTED_EXTENSIONS.join(" ")}</span>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPTED_EXTENSIONS.join(",")}
          className="sr-only"
          onChange={(e) => choose(e.target.files)}
        />
      </label>
      {files.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm">
          {files.map((f) => (
            <li key={f.name} className="flex justify-between gap-3">
              <span className="truncate">{f.name}</span>
              <span className="shrink-0 text-slate-500">{(f.size / 1024).toFixed(0)} KB</span>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="mt-3 text-sm text-rose-700">{error}</p>}
      <div className="mt-4 flex gap-2">
        <button
          type="button"
          disabled={busy || files.length === 0 || error !== null}
          onClick={submit}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {busy ? "Uploading…" : "Analyse"}
        </button>
        {files.length > 0 && !busy && (
          <button
            type="button"
            onClick={() => {
              setFiles([]);
              setError(null);
              if (input.current) input.current.value = "";
            }}
            className="rounded-lg px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100"
          >
            Clear
          </button>
        )}
      </div>
    </Card>
  );
}

const STATUS_TONE = { COMPLETE: "ok", FAILED: "danger", RUNNING: "wait", PENDING: "wait" } as const;

function Recent() {
  const [items, setItems] = useState<AnalysisSummary[] | null>(null);
  useEffect(() => {
    api.list(10).then(setItems, () => setItems([]));
  }, []);
  if (!items?.length) return null;
  return (
    <section>
      <h2 className="mb-3 text-lg font-semibold tracking-tight">Recent analyses</h2>
      <Card className="divide-y divide-slate-100">
        {items.map((a) => (
          <button
            type="button"
            key={a.analysis_id}
            onClick={() => navigate(`/a/${a.analysis_id}`)}
            className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-left text-sm hover:bg-slate-50"
          >
            <Badge tone={STATUS_TONE[a.status]}>{a.status.toLowerCase()}</Badge>
            {a.mode === "replay" && <Badge tone="warn">replay</Badge>}
            <span className="font-medium">{a.topic ? pretty(a.topic) : a.sources.join(" · ") || "Upload"}</span>
            <span className="ml-auto text-slate-500">
              {a.status === "COMPLETE" &&
                `${a.counts.contradictions ?? 0} contradictions · ${a.counts.explained ?? 0} explained · `}
              {new Date(a.created_at).toLocaleString()}
            </span>
          </button>
        ))}
      </Card>
    </section>
  );
}

export function HomePage() {
  return (
    <div className="space-y-8">
      <div className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight">Where do your sources really disagree?</h1>
        <p className="mt-3 text-slate-600">
          ClashMap reads 2–4 documents on one topic and a team of agents extracts claims, lines them up, flags
          candidate contradictions and then <span className="font-medium text-slate-800">checks its own work</span>: a
          verifier throws out false alarms caused by unit differences, different time periods or different stated
          conditions. Every finding comes with the exact sentences from each source.
        </p>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Samples />
        <Upload />
      </div>
      <Recent />
      <section>
        <h2 className="mb-3 text-lg font-semibold tracking-tight">Four kinds of contradiction</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(TYPE_HELP).map(([type, help]) => (
            <Card key={type} className="p-4">
              <p className="text-sm font-semibold">{type}</p>
              <p className="mt-1 text-sm text-slate-600">{help}</p>
            </Card>
          ))}
        </div>
      </section>
    </div>
  );
}
