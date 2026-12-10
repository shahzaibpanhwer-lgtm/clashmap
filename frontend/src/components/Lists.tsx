import { useState } from "react";
import { cleanProse, formatDuration, STAGE_LABEL, sourceName } from "../logic";
import type { Claim, DocumentMeta, Finding, TraceStep } from "../types";
import { EvidencePanel } from "./Evidence";
import { Badge, Card, findingAnchor, TypeBadge } from "./ui";

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Consensus or unique insights: compact rows, evidence one click away. */
export function FindingList({
  findings,
  claims,
  metas,
  documents,
  showSources = true,
}: {
  findings: Finding[];
  claims: Map<string, Claim>;
  metas: DocumentMeta[];
  documents: Parameters<typeof EvidencePanel>[0]["documents"];
  showSources?: boolean;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const names = new Map(metas.map((m) => [m.doc_id, sourceName(m)]));
  return (
    <Card className="divide-y divide-slate-100">
      {findings.map((f) => {
        const docs = [...new Set(f.claim_ids.map((id) => claims.get(id)?.doc_id).filter(Boolean))] as string[];
        const isOpen = open === f.finding_id;
        return (
          <div key={f.finding_id} id={findingAnchor(f.finding_id)} className="scroll-mt-6 px-5 py-3">
            <button
              type="button"
              onClick={() => setOpen(isOpen ? null : f.finding_id)}
              className="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1 text-left"
              aria-expanded={isOpen}
            >
              <span className="font-medium">{capital(f.subject)}</span>
              {showSources &&
                docs.map((d) => (
                  <Badge key={d}>{names.get(d) ?? d}</Badge>
                ))}
              <span className="ml-auto text-xs text-indigo-600">{isOpen ? "Hide evidence" : "Evidence"}</span>
            </button>
            {f.kind === "UNIQUE" ? (
              <p className="mt-1 text-sm text-slate-600">{claims.get(f.claim_ids[0])?.text}</p>
            ) : (
              f.rationale && <p className="mt-1 text-sm text-slate-600">{cleanProse(f.rationale)}</p>
            )}
            {isOpen && (
              <div className="mt-3">
                <EvidencePanel finding={f} claims={claims} metas={metas} documents={documents} />
              </div>
            )}
          </div>
        );
      })}
    </Card>
  );
}

/** What the verifier threw out, and why. Collapsed: present, never hidden. */
export function RejectedList({ findings }: { findings: Finding[] }) {
  return (
    <details className="group rounded-xl border border-slate-200 bg-white shadow-sm">
      <summary className="cursor-pointer list-none px-5 py-3 text-sm font-medium text-slate-700">
        <span className="mr-2 inline-block transition-transform group-open:rotate-90">▸</span>
        {findings.length} candidate{findings.length === 1 ? "" : "s"} rejected by the verifier
        <span className="ml-2 font-normal text-slate-500">— flagged by the judge, not real disagreements</span>
      </summary>
      <ul className="divide-y divide-slate-100 border-t border-slate-100">
        {findings.map((f) => (
          <li key={f.finding_id} id={findingAnchor(f.finding_id)} className="scroll-mt-6 px-5 py-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{capital(f.subject)}</span>
              <span className="text-xs text-slate-500">judge said</span>
              <TypeBadge type={f.original_contradiction_type ?? f.contradiction_type} />
            </div>
            <p className="mt-1 text-slate-600">{cleanProse(f.verifier_reason)}</p>
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Per-agent accounting: the agentic behaviour, auditable. */
export function TraceTable({ trace }: { trace: TraceStep[] }) {
  const total = trace.reduce((sum, s) => sum + (s.duration_ms ?? 0), 0);
  return (
    <details className="group rounded-xl border border-slate-200 bg-white shadow-sm">
      <summary className="cursor-pointer list-none px-5 py-3 text-sm font-medium text-slate-700">
        <span className="mr-2 inline-block transition-transform group-open:rotate-90">▸</span>
        Agent trace <span className="font-normal text-slate-500">— models, calls, self-corrections, tokens, time ({formatDuration(total)} total)</span>
      </summary>
      <div className="overflow-x-auto border-t border-slate-100">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              {["Agent", "Model", "In → out", "Calls", "Self-corr.", "Tokens in / out", "Quota wait", "Time"].map((h) => (
                <th key={h} className="px-4 py-2 font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {trace.map((s) => (
              <tr key={s.step_index}>
                <td className="px-4 py-2 font-medium">{STAGE_LABEL[s.agent]}</td>
                <td className="px-4 py-2 text-slate-600">
                  {s.model ?? "—"}
                  {s.detail.model_fallback && <span className="block text-[11px] text-amber-700">fallback from {String(s.detail.model_fallback).split(" -> ")[0]}</span>}
                </td>
                <td className="px-4 py-2">{s.inputs_count} → {s.outputs_count}</td>
                <td className="px-4 py-2">{s.llm_calls}</td>
                <td className="px-4 py-2">{s.retries}</td>
                <td className="px-4 py-2">{s.prompt_tokens ?? 0} / {s.output_tokens ?? 0}</td>
                <td className="px-4 py-2">{Number(s.detail.quota_wait_s ?? 0)} s</td>
                <td className="px-4 py-2">{formatDuration(s.duration_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
