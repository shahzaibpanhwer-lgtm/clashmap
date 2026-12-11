import { motion, useReducedMotion } from "motion/react";
import { Fragment } from "react";
import { formatDuration, STAGE_LABEL, STAGE_ROLE, STAGES, stageSummary } from "../logic";
import type { AnalysisStatus, TraceStep } from "../types";
import { cx, EASE } from "./ui";

type State = TraceStep["status"] | "PENDING";

function extras(step: TraceStep): string {
  const bits: string[] = [];
  if (step.llm_calls) bits.push(`${step.llm_calls} model call${step.llm_calls > 1 ? "s" : ""}`);
  if (step.retries) bits.push(`${step.retries} self-correction${step.retries > 1 ? "s" : ""}`);
  const wait = Number(step.detail.quota_wait_s ?? 0);
  if (wait) bits.push(`${wait} s paced for quota`);
  const rules = Number(step.detail.deterministic_rejections ?? 0);
  if (rules) bits.push(`${rules} settled in Python`);
  const looks = Number(step.detail.context_requests ?? 0);
  if (looks) bits.push(`${looks} second look${looks > 1 ? "s" : ""}`);
  const changed = Number(step.detail.rulings_changed ?? 0);
  if (changed) bits.push(`${changed} ruling${changed > 1 ? "s" : ""} changed on a second look`);
  if (step.detail.model_fallback) bits.push("fallback model");
  return bits.join(", ");
}

function Station({ state }: { state: State }) {
  return (
    <span
      className={cx(
        "relative z-10 grid h-4 w-4 shrink-0 place-items-center rounded-full border-2 transition-colors duration-300",
        state === "PENDING" && "border-rule bg-paper",
        state === "RUNNING" && "breathe border-brand bg-mark",
        state === "OK" && "border-brand bg-brand",
        state === "FAILED" && "border-clash bg-clash",
      )}
    >
      {state === "OK" && (
        <svg viewBox="0 0 12 12" className="h-2.5 w-2.5 text-paper" aria-hidden>
          <path d="M2.5 6.2 5 8.6l4.5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )}
    </span>
  );
}

/** The six agents as one route: each station fills as its agent finishes. */
export function Pipeline({ trace, status }: { trace: TraceStep[]; status: AnalysisStatus }) {
  const reduce = useReducedMotion();
  const byAgent = new Map(trace.map((s) => [s.agent, s]));
  const latest = [...STAGES].reverse().find((a) => byAgent.has(a));
  const latestStep = latest ? byAgent.get(latest)! : null;
  const line = (state: State) => (
    <span className="relative mx-1 h-[2px] flex-1 bg-rule">
      <motion.span
        className="absolute inset-0 origin-left bg-brand"
        initial={false}
        animate={{ scaleX: state === "OK" ? 1 : 0 }}
        transition={{ duration: reduce ? 0 : 0.6, ease: EASE }}
      />
    </span>
  );
  return (
    <>
    {/* Phone: one compact route, and the stage in progress in words. */}
    <div className="lg:hidden">
      <div className="flex items-center">
        {STAGES.map((agent, i) => {
          const state: State = byAgent.get(agent)?.status ?? "PENDING";
          return (
            <Fragment key={agent}>
              <Station state={state} />
              {i < STAGES.length - 1 && line(state)}
            </Fragment>
          );
        })}
      </div>
      {latest && latestStep && (
        <motion.div key={`${latest}:${latestStep.status}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mt-3">
          <p className="text-[15px] font-bold">
            {STAGES.indexOf(latest) + 1} of {STAGES.length}: {STAGE_LABEL[latest]}
            {latestStep.status === "OK" && latestStep.duration_ms != null && (
              <span className="ml-2 text-[13px] font-medium text-pencil tabular-nums">{formatDuration(latestStep.duration_ms)}</span>
            )}
          </p>
          <p className="text-[13px] leading-snug text-pencil">
            {latestStep.status === "OK" ? stageSummary(latestStep) : latestStep.status === "FAILED" ? latestStep.error : STAGE_ROLE[latest]}
          </p>
        </motion.div>
      )}
    </div>
    <ol className="hidden lg:grid lg:grid-cols-6">
      {STAGES.map((agent, i) => {
        const step = byAgent.get(agent);
        const state: State = step?.status ?? "PENDING";
        const stalled = !step && status === "FAILED";
        const last = i === STAGES.length - 1;
        const info = step ? extras(step) : "";
        return (
          <li key={agent} className="min-w-0" title={info || undefined}>
            <div className="flex items-center">
              <Station state={state} />
              {!last && <span className="hidden flex-1 lg:flex">{line(state)}</span>}
            </div>
            <div className="mt-3 pr-4">
              <p className={cx("flex flex-wrap items-baseline gap-x-2 text-[15px] font-bold", (state === "PENDING" || stalled) && "text-faint")}>
                {STAGE_LABEL[agent]}
                {step?.duration_ms != null && state === "OK" && (
                  <span className="text-[13px] font-medium text-pencil tabular-nums">{formatDuration(step.duration_ms)}</span>
                )}
              </p>
              <motion.p
                key={state}
                initial={{ opacity: 0, y: 3 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35 }}
                className={cx(
                  "mt-0.5 text-[13px] leading-snug",
                  state === "OK" && "text-ink",
                  state === "FAILED" && "text-clash",
                  state === "RUNNING" && "text-pencil",
                  state === "PENDING" && "text-faint",
                )}
              >
                {state === "OK" ? stageSummary(step!) : state === "FAILED" ? step!.error : STAGE_ROLE[agent]}
              </motion.p>
              {state === "OK" && info && <p className="mt-1 text-[13px] leading-snug text-pencil">{info}</p>}
            </div>
          </li>
        );
      })}
    </ol>
    </>
  );
}
