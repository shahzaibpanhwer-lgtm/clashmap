import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { cleanProse, formatDuration, STAGE_LABEL, sourceName } from "../logic";
import type { Claim, DocumentMeta, Finding, IngestedDocument, TraceStep } from "../types";
import { EvidencePanel } from "./Evidence";
import { VerifierTrail } from "./VerifierTrail";
import { capital, cx, EASE, findingAnchor, jumpTo, TypeLabel } from "./ui";

/** Agreements or single-source points: compact rows, evidence one click away. */
export function FindingList({
  findings,
  claims,
  metas,
  documents,
  openId = null,
}: {
  findings: Finding[];
  claims: Map<string, Claim>;
  metas: DocumentMeta[];
  documents: Map<string, IngestedDocument>;
  /** A finding to open and scroll to, e.g. from a link elsewhere in the workspace. */
  openId?: string | null;
}) {
  const [open, setOpen] = useState<string | null>(openId);
  useEffect(() => {
    if (!openId) return;
    setOpen(openId);
    const t = window.setTimeout(() => jumpTo(findingAnchor(openId)), 60);
    return () => window.clearTimeout(t);
  }, [openId]);
  const names = new Map(metas.map((m) => [m.doc_id, sourceName(m)]));
  return (
    <div className="divide-y divide-rule">
      {findings.map((f) => {
        const docs = [...new Set(f.claim_ids.map((id) => claims.get(id)?.doc_id).filter(Boolean))] as string[];
        const isOpen = open === f.finding_id;
        const text = f.kind === "UNIQUE" ? claims.get(f.claim_ids[0])?.text : cleanProse(f.rationale, metas);
        return (
          <div key={f.finding_id} id={findingAnchor(f.finding_id)} className="scroll-mt-8 rounded-xl py-4">
            <button
              type="button"
              onClick={() => setOpen(isOpen ? null : f.finding_id)}
              className="group grid w-full gap-x-6 gap-y-1 text-left md:grid-cols-[minmax(0,15rem)_minmax(0,1fr)_auto]"
              aria-expanded={isOpen}
            >
              <span>
                <span className="block text-[15px] font-bold leading-snug">{capital(f.subject)}</span>
                <span className="block text-[13px] text-pencil">{docs.map((d) => names.get(d) ?? d).join(", ")}</span>
              </span>
              <span className="text-[15px] leading-relaxed text-ink/80">{text}</span>
              <span className="text-[13px] font-semibold text-ink underline decoration-ink/25 underline-offset-4 group-hover:decoration-ink">
                {isOpen ? "Hide evidence" : "Evidence"}
              </span>
            </button>
            <AnimatePresence initial={false}>
              {isOpen && (
                <motion.div
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ duration: 0.35, ease: EASE }}
                  className="overflow-hidden"
                >
                  <div className="pt-4">
                    <EvidencePanel finding={f} claims={claims} metas={metas} documents={documents} />
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        );
      })}
    </div>
  );
}

/** What the verifier threw out, struck through like a crossed-out line in an audit. */
export function RejectedList({ findings, metas = [] }: { findings: Finding[]; metas?: DocumentMeta[] }) {
  return (
    <ul className="divide-y divide-rule">
      {findings.map((f) => (
        <motion.li
          layoutId={f.finding_id}
          key={f.finding_id}
          id={findingAnchor(f.finding_id)}
          transition={{ layout: { duration: 0.7, ease: EASE } }}
          className="grid scroll-mt-8 gap-x-6 gap-y-1 rounded-xl py-4 md:grid-cols-[minmax(0,15rem)_minmax(0,1fr)]"
        >
          <span>
            <span className="block text-[15px] font-bold leading-snug text-pencil line-through decoration-clash decoration-2">
              {capital(f.subject)}
            </span>
            <span className="text-[13px] text-pencil">
              Judge said <TypeLabel type={f.original_contradiction_type ?? f.contradiction_type} />
            </span>
          </span>
          <span className="text-[15px] leading-relaxed text-ink/80">
            {cleanProse(f.verifier_reason, metas)}
            <VerifierTrail trail={f.verifier_trail} metas={metas} />
          </span>
        </motion.li>
      ))}
    </ul>
  );
}

/** Per-agent accounting: the agentic behaviour, auditable. */
export function TraceTable({ trace, defaultOpen = false }: { trace: TraceStep[]; defaultOpen?: boolean }) {
  const total = trace.reduce((sum, s) => sum + (s.duration_ms ?? 0), 0);
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full flex-wrap items-baseline gap-x-4 gap-y-1 text-left"
      >
        <span className="text-[24px] font-bold tracking-[-0.02em]">Agent trace</span>
        <span className="text-[14px] text-pencil">
          Models, calls, self-corrections, tokens and time for every agent. {formatDuration(total)} in total.
        </span>
        <span className="ml-auto text-[13px] font-semibold underline decoration-ink/25 underline-offset-4">{open ? "Hide" : "Show"}</span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.35, ease: EASE }}
            className="overflow-hidden"
          >
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[760px] text-[14px]">
                <thead className="border-b border-ink text-left">
                  <tr>
                    {["Agent", "Model", "In → out", "Calls", "Self-corrections", "Tokens in / out", "Quota wait", "Time"].map((h) => (
                      <th key={h} className="py-2 pr-4 font-bold">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  {trace.map((s) => (
                    <tr key={s.step_index} className="border-b border-rule">
                      <td className="py-2.5 pr-4 font-semibold">{STAGE_LABEL[s.agent]}</td>
                      <td className="py-2.5 pr-4 text-ink/80">
                        {s.model ?? "—"}
                        {s.detail.model_fallback && (
                          <span className="block text-[13px] text-pencil">fallback from {String(s.detail.model_fallback).split(" -> ")[0]}</span>
                        )}
                      </td>
                      <td className="py-2.5 pr-4">{s.inputs_count} → {s.outputs_count}</td>
                      <td className="py-2.5 pr-4">{s.llm_calls}</td>
                      <td className={cx("py-2.5 pr-4", s.retries > 0 && "font-bold")}>{s.retries}</td>
                      <td className="py-2.5 pr-4">{(s.prompt_tokens ?? 0).toLocaleString()} / {(s.output_tokens ?? 0).toLocaleString()}</td>
                      <td className="py-2.5 pr-4">{Number(s.detail.quota_wait_s ?? 0)} s</td>
                      <td className="py-2.5 pr-4">{formatDuration(s.duration_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
