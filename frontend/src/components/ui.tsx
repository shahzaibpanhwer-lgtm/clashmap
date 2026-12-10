import type { ReactNode } from "react";
import { TYPE_HELP } from "../logic";
import type { ContradictionType } from "../types";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

type Tone = "ok" | "wait" | "warn" | "info" | "muted" | "danger" | "neutral";

const TONES: Record<Tone, string> = {
  ok: "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
  wait: "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
  warn: "bg-amber-50 text-amber-800 ring-amber-600/25",
  info: "bg-sky-50 text-sky-800 ring-sky-600/20",
  muted: "bg-slate-100 text-slate-600 ring-slate-500/20",
  danger: "bg-rose-50 text-rose-800 ring-rose-600/20",
  neutral: "bg-white text-slate-700 ring-slate-300",
};

export function Badge({ tone = "neutral", title, children }: { tone?: Tone; title?: string; children: ReactNode }) {
  return (
    <span
      title={title}
      className={cx("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset", TONES[tone])}
    >
      {children}
    </span>
  );
}

const TYPE_TONE: Record<ContradictionType, Tone> = {
  DIRECT: "danger",
  NUMERIC: "danger",
  TEMPORAL: "info",
  CONDITIONAL: "info",
};

export function TypeBadge({ type }: { type: ContradictionType | null }) {
  if (!type) return null;
  return (
    <Badge tone={TYPE_TONE[type]} title={TYPE_HELP[type]}>
      {type}
    </Badge>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={cx("animate-spin text-indigo-600", className)} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" className="opacity-20" />
      <path d="M22 12a10 10 0 0 0-10-10" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function Section({
  id,
  title,
  count,
  hint,
  children,
}: {
  id?: string;
  title: string;
  count?: number;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-6">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-lg font-semibold tracking-tight">
          {title}
          {count !== undefined && <span className="ml-2 text-slate-400 font-normal">{count}</span>}
        </h2>
        {hint && <p className="text-sm text-slate-500">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

export function Card({ className, children, id }: { className?: string; children: ReactNode; id?: string }) {
  return (
    <div id={id} className={cx("rounded-xl border border-slate-200 bg-white shadow-sm scroll-mt-6", className)}>
      {children}
    </div>
  );
}

export function Pct({ value }: { value: number }) {
  return <span className="tabular-nums">{Math.round(value * 100)}%</span>;
}

/** Scroll to a finding card and flash it, without touching the hash route. */
export function jumpTo(elementId: string) {
  const el = document.getElementById(elementId);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.remove("just-ruled");
  void el.offsetWidth; // restart the animation
  el.classList.add("just-ruled");
}

export const findingAnchor = (findingId: string) => `finding-${findingId}`;
