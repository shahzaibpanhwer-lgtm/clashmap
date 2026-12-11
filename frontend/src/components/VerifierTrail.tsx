import type { DocumentMeta } from "../types";
import { cleanProse } from "../logic";

/**
 * The verifier's own steps when one reading was not enough: what it leaned
 * towards, what it asked to read, and what the wider reading decided. Shown
 * only for findings where it took that second look.
 */
export function VerifierTrail({ trail, metas }: { trail?: string[]; metas: DocumentMeta[] }) {
  if (!trail?.length) return null;
  return (
    <div className="mt-3 max-w-[75ch] rounded-lg border border-brand/25 bg-brand/[0.04] px-4 py-3">
      <p className="flex items-center gap-2 text-[12px] font-bold uppercase tracking-[0.08em] text-brand">
        <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" aria-hidden>
          <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
          <path d="m10.5 10.5 3.5 3.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
        The verifier took a second look
      </p>
      <ol className="mt-2 space-y-1.5">
        {trail.map((step, i) => (
          <li key={i} className="flex gap-2.5 text-[14px] leading-relaxed text-ink/80">
            <span className="mt-[3px] grid h-[18px] w-[18px] shrink-0 place-items-center rounded-full bg-brand text-[11px] font-bold text-paper">
              {i + 1}
            </span>
            <span>{cleanProse(step, metas)}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
