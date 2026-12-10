import { formatDuration, STAGE_LABEL, STAGE_ROLE, STAGES, stageSummary } from "../logic";
import type { AnalysisStatus, TraceStep } from "../types";
import { cx, Spinner } from "./ui";

function StatusIcon({ status }: { status: TraceStep["status"] | "PENDING" }) {
  if (status === "RUNNING") return <Spinner className="h-4 w-4" />;
  if (status === "OK")
    return (
      <svg viewBox="0 0 20 20" className="h-4 w-4 text-emerald-600" fill="currentColor" aria-label="done">
        <path fillRule="evenodd" d="M16.7 5.3a1 1 0 0 1 0 1.4l-7.5 7.5a1 1 0 0 1-1.4 0L3.3 9.7a1 1 0 1 1 1.4-1.4l3.8 3.8 6.8-6.8a1 1 0 0 1 1.4 0Z" clipRule="evenodd" />
      </svg>
    );
  if (status === "FAILED")
    return <span className="text-sm font-bold text-rose-600" aria-label="failed">✕</span>;
  return <span className="block h-2.5 w-2.5 rounded-full bg-slate-300" aria-label="waiting" />;
}

function Extras({ step }: { step: TraceStep }) {
  const bits: string[] = [];
  if (step.llm_calls) bits.push(`${step.llm_calls} model call${step.llm_calls > 1 ? "s" : ""}`);
  if (step.retries) bits.push(`${step.retries} self-correction${step.retries > 1 ? "s" : ""}`);
  const wait = Number(step.detail.quota_wait_s ?? 0);
  if (wait) bits.push(`${wait}s paced for quota`);
  const rules = Number(step.detail.deterministic_rejections ?? 0);
  if (rules) bits.push(`${rules} settled in Python`);
  return (
    <>
      {bits.length > 0 && <p className="mt-1 text-[11px] text-slate-400">{bits.join(" · ")}</p>}
      {step.detail.model_fallback && (
        <p className="mt-1 text-[11px] text-amber-700" title="Daily quota spent on the configured model">
          fell back: {String(step.detail.model_fallback).replace(" -> ", " → ")}
        </p>
      )}
    </>
  );
}

/** The agents as a live strip: waiting, running, done, with what each did. */
export function Pipeline({ trace, status }: { trace: TraceStep[]; status: AnalysisStatus }) {
  const byAgent = new Map(trace.map((s) => [s.agent, s]));
  return (
    <ol className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
      {STAGES.map((agent, i) => {
        const step = byAgent.get(agent);
        const state = step?.status ?? "PENDING";
        const stalled = !step && status === "FAILED";
        return (
          <li
            key={agent}
            className={cx(
              "relative rounded-lg border p-3 transition-colors",
              state === "RUNNING" && "border-indigo-300 bg-indigo-50/60",
              state === "OK" && "border-slate-200 bg-white",
              state === "FAILED" && "border-rose-300 bg-rose-50",
              state === "PENDING" && "border-dashed border-slate-200 bg-slate-50/50",
              agent === "verifier" && state !== "PENDING" && "ring-1 ring-indigo-200",
            )}
          >
            <div className="flex items-center gap-2">
              <StatusIcon status={state} />
              <span className={cx("text-sm font-semibold", (state === "PENDING" || stalled) && "text-slate-400")}>
                {i + 1}. {STAGE_LABEL[agent]}
              </span>
              {step?.duration_ms != null && (
                <span className="ml-auto text-[11px] tabular-nums text-slate-400">{formatDuration(step.duration_ms)}</span>
              )}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              {step?.status === "OK" ? stageSummary(step) : step?.status === "FAILED" ? step.error : STAGE_ROLE[agent]}
            </p>
            {step && <Extras step={step} />}
          </li>
        );
      })}
    </ol>
  );
}
