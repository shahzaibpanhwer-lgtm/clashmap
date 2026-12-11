import { animate, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { TYPE_HELP, type RulingState } from "../logic";
import type { ContradictionType } from "../types";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Shared easing: quick out, soft landing. */
export const EASE = [0.22, 0.8, 0.2, 1] as const;

export const button = {
  primary:
    "inline-flex items-center justify-center gap-2 rounded-full bg-brand px-5 py-2.5 text-[15px] font-semibold text-paper transition hover:bg-brand/85 active:scale-[0.98] disabled:opacity-40",
  secondary:
    "inline-flex items-center justify-center gap-2 rounded-full border border-ink/80 px-5 py-2.5 text-[15px] font-semibold text-ink transition hover:bg-wash active:scale-[0.98] disabled:opacity-40",
  quiet: "text-[14px] font-semibold text-ink underline decoration-ink/25 underline-offset-4 transition hover:decoration-ink",
};

const TYPE_WORD: Record<ContradictionType, string> = {
  DIRECT: "Direct",
  NUMERIC: "Numeric",
  TEMPORAL: "Temporal",
  CONDITIONAL: "Conditional",
};

/** The contradiction type as a word, coloured by whether the clash stands. */
export function TypeLabel({ type, standing = true }: { type: ContradictionType | null; standing?: boolean }) {
  if (!type) return null;
  return (
    <span
      title={TYPE_HELP[type]}
      className={cx("text-[13px] font-bold", standing ? "text-clash" : "text-steel")}
    >
      {TYPE_WORD[type]}
    </span>
  );
}

const STAMP: Record<RulingState, { text: string; className: string }> = {
  confirmed: { text: "Confirmed by verifier", className: "border-clash text-clash" },
  explained: { text: "Explained by verifier", className: "border-steel text-steel" },
  rejected: { text: "Rejected by verifier", className: "border-pencil text-pencil" },
  checking: { text: "Awaiting verification", className: "border-transparent bg-mark text-ink breathe" },
  unverified: { text: "Unverified", className: "border-pencil text-pencil" },
};

/** The verifier's ruling, pressed on like a rubber stamp when it lands. */
export function Stamp({ state }: { state: RulingState }) {
  const reduce = useReducedMotion();
  const s = STAMP[state];
  const pressed = state === "confirmed" || state === "explained" || state === "rejected";
  return (
    <motion.span
      key={state}
      initial={pressed && !reduce ? { scale: 1.6, opacity: 0, rotate: -6 } : false}
      animate={{ scale: 1, opacity: 1, rotate: pressed ? -1.5 : 0 }}
      transition={{ type: "spring", stiffness: 520, damping: 22 }}
      className={cx("inline-block rounded-md border-[1.5px] px-2 py-0.5 text-[13px] font-bold", s.className)}
    >
      {s.text}
    </motion.span>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={cx("animate-spin text-ink", className)} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2.5" className="opacity-15" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  );
}

/** A number that counts to its value when it changes. */
export function CountUp({ value, className }: { value: number; className?: string }) {
  const reduce = useReducedMotion();
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  useEffect(() => {
    if (reduce || from.current === value) {
      from.current = value;
      setShown(value);
      return;
    }
    const controls = animate(from.current, value, {
      duration: 0.7,
      ease: EASE,
      onUpdate: (v) => setShown(Math.round(v)),
    });
    from.current = value;
    return () => controls.stop();
  }, [value, reduce]);
  return <span className={cx("tabular-nums", className)}>{shown}</span>;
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
    <motion.section
      id={id}
      layout="position"
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5, ease: EASE }}
      className="scroll-mt-8 border-t border-ink pt-5"
    >
      <div className="mb-5 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h2 className="text-[24px] font-bold leading-tight tracking-[-0.02em]">
          {title}
          {count !== undefined && <span className="ml-2 font-semibold text-faint tabular-nums">{count}</span>}
        </h2>
        {hint && <p className="text-[14px] text-pencil">{hint}</p>}
      </div>
      {children}
    </motion.section>
  );
}

export function Pct({ value }: { value: number }) {
  return <span className="tabular-nums">{Math.round(value * 100)}%</span>;
}

/** Scroll to a finding and flash it, without touching the hash route. */
export function jumpTo(elementId: string) {
  const el = document.getElementById(elementId);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.remove("just-ruled");
  void el.offsetWidth; // restart the animation
  el.classList.add("just-ruled");
}

export const findingAnchor = (findingId: string) => `finding-${findingId}`;
