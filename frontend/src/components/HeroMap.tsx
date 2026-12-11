import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";
import { STAGE_LABEL, STAGES } from "../logic";
import { CountUp, cx } from "./ui";

/**
 * The start page's moving picture: the recorded gold run, told in ten seconds.
 * Three sources on a time axis; the judge raises six candidate clashes, the
 * verifier explains two away (an update, a stated condition), the four that
 * stand stay red and the agreements are drawn below. Counts, sources and which
 * pairs clash are the real ones from backend/demo/recordings/gold_2027.json.
 */
const SOURCES = [
  { name: "Aurum Capital", date: "Jan 2026", x: 70 },
  { name: "Northbridge", date: "Mar 2026", x: 280 },
  { name: "Meridian Global", date: "Jun 2026", x: 490 },
];
const AXIS = 196;

type Arc = { from: number; to: number; h: number; ruling: "confirmed" | "explained" };
/** Above the axis: the six candidates and how the verifier ruled on each. */
const CLASHES: Arc[] = [
  { from: 0, to: 1, h: 96, ruling: "confirmed" }, // 2027 average gold price
  { from: 0, to: 1, h: 128, ruling: "confirmed" }, // 2027 mine supply
  { from: 0, to: 2, h: 206, ruling: "confirmed" }, // Fed rate cuts in 2027
  { from: 0, to: 2, h: 176, ruling: "explained" }, // fed funds rate, end 2026: an update
  { from: 1, to: 2, h: 110, ruling: "confirmed" }, // Indian jewellery demand
  { from: 1, to: 2, h: 142, ruling: "explained" }, // price under a dollar scenario: conditional
];
/** Below the axis: the four agreements. */
const AGREEMENTS = [
  { from: 0, to: 2, h: 82 },
  { from: 1, to: 2, h: 48 },
  { from: 0, to: 1, h: 48 },
  { from: 0, to: 1, h: 70 },
];

const path = (from: number, to: number, h: number, below = false) => {
  const x1 = SOURCES[from].x;
  const x2 = SOURCES[to].x;
  const y = below ? AXIS + h : AXIS - h;
  return `M ${x1} ${AXIS} C ${x1} ${y}, ${x2} ${y}, ${x2} ${AXIS}`;
};

/** Each beat: when it starts (ms), which agent is working, and what it says. */
const BEATS = [
  { at: 0, stage: 0, line: "Reading three outlook reports on gold in 2027" },
  { at: 900, stage: 1, line: "32 claims pulled out, each with its exact quote" },
  { at: 1900, stage: 2, line: "Claims lined up across sources by subject" },
  { at: 2800, stage: 3, line: "6 candidate contradictions raised" },
  { at: 4600, stage: 4, line: "Re-checking every candidate against its source" },
  { at: 6400, stage: 4, line: "2 overruled: one is an update, one depends on a stated condition" },
  { at: 8800, stage: 5, line: "Summary and takeaways written from the 4 that stand" },
];
const LOOP_MS = 13500;
const RULED = 5;
const DONE = BEATS.length - 1;

export function HeroMap() {
  const reduce = useReducedMotion();
  const [round, setRound] = useState(0);
  const [beat, setBeat] = useState(reduce ? DONE : 0);

  useEffect(() => {
    if (reduce) return;
    const timers = BEATS.slice(1).map((b, i) => window.setTimeout(() => setBeat(i + 1), b.at));
    timers.push(
      window.setTimeout(() => {
        setBeat(0);
        setRound((r) => r + 1);
      }, LOOP_MS),
    );
    return () => timers.forEach(clearTimeout);
  }, [round, reduce]);

  const raised = beat >= 3;
  const checking = beat === 4;
  const ruled = beat >= RULED;
  const done = beat === DONE;
  const stage = BEATS[beat].stage;

  return (
    <div className="relative">
      <div className="overflow-hidden rounded-2xl border border-rule bg-paper shadow-[0_30px_80px_-40px_rgba(16,20,24,0.45)]">
        <div className="flex items-center gap-2 border-b border-rule bg-wash/70 px-4 py-2.5">
          {/* Window controls, as on a Mac: close, minimise, full screen. */}
          <span className="h-3 w-3 rounded-full bg-[#ff5f57] ring-1 ring-black/10" />
          <span className="h-3 w-3 rounded-full bg-[#febc2e] ring-1 ring-black/10" />
          <span className="h-3 w-3 rounded-full bg-[#28c840] ring-1 ring-black/10" />
          <span className="ml-2 truncate text-[12px] font-semibold text-pencil">Gold 2027 · recorded run</span>
          <span className="ml-auto inline-flex shrink-0 items-center gap-1.5 text-[12px] font-semibold text-brand">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand/60 motion-reduce:hidden" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-brand" />
            </span>
            {ruled ? "Verified" : "Running"}
          </span>
        </div>

        <div className="px-4 pt-4 sm:px-6">
          <div className="grid grid-cols-3 gap-2">
            {[
              { label: "Genuine", value: 4, tone: "text-clash", bg: "bg-clash/[0.07]" },
              { label: "Explained", value: 2, tone: "text-steel", bg: "bg-steel/[0.07]" },
              { label: "Agreements", value: 4, tone: "text-agree", bg: "bg-agree/[0.07]" },
            ].map((k) => (
              <div key={k.label} className={cx("rounded-xl px-3 py-2 transition-colors duration-500", ruled ? k.bg : "bg-wash")}>
                <span className={cx("block text-[24px] font-extrabold leading-none tracking-[-0.03em] transition-colors duration-500", ruled ? k.tone : "text-faint")}>
                  <CountUp value={ruled ? k.value : 0} />
                </span>
                <span className="mt-1 block text-[12px] font-semibold text-pencil">{k.label}</span>
              </div>
            ))}
          </div>

          <svg viewBox="0 0 560 290" className="mt-2 block w-full" role="img" aria-label="Clash map of the recorded gold run: four genuine contradictions, two explained, four agreements">
            <line x1={40} x2={520} y1={AXIS} y2={AXIS} stroke="var(--color-rule)" strokeWidth={1.5} />
            <AnimatePresence>
              {raised &&
                CLASHES.map((a, i) => {
                  const explained = ruled && a.ruling === "explained";
                  const phase = ruled ? a.ruling : checking ? "checking" : "candidate";
                  return (
                    <motion.path
                      key={`${round}-${i}-${phase}`}
                      d={path(a.from, a.to, a.h)}
                      fill="none"
                      stroke={explained ? "var(--color-steel)" : "var(--color-clash)"}
                      strokeWidth={explained ? 2 : ruled ? 2.75 : 2}
                      strokeLinecap="round"
                      strokeDasharray={explained ? "0.5 7" : undefined}
                      className={checking ? "arc-checking" : undefined}
                      initial={ruled || checking ? { opacity: 0.4 } : { pathLength: 0, opacity: 1 }}
                      animate={ruled || checking ? { opacity: 1 } : { pathLength: 1, opacity: 1 }}
                      exit={{ opacity: 0, transition: { duration: 0.2 } }}
                      transition={{ duration: ruled || checking ? 0.45 : 0.7, delay: ruled || checking ? 0 : i * 0.12, ease: [0.16, 1, 0.3, 1] }}
                    />
                  );
                })}
              {ruled &&
                AGREEMENTS.map((a, i) => (
                  <motion.path
                    key={`${round}-agree-${i}`}
                    d={path(a.from, a.to, a.h, true)}
                    fill="none"
                    stroke="var(--color-agree)"
                    strokeWidth={1.75}
                    strokeLinecap="round"
                    initial={{ pathLength: 0 }}
                    animate={{ pathLength: 1 }}
                    exit={{ opacity: 0, transition: { duration: 0.2 } }}
                    transition={{ duration: 0.8, delay: 0.3 + i * 0.12, ease: [0.16, 1, 0.3, 1] }}
                  />
                ))}
            </AnimatePresence>
            {SOURCES.map((s) => (
              <g key={s.name}>
                <circle cx={s.x} cy={AXIS} r={7} fill="var(--color-paper)" />
                <circle cx={s.x} cy={AXIS} r={5} fill="var(--color-ink)" />
              </g>
            ))}
          </svg>
          <div className="relative -mt-1 h-10">
            {SOURCES.map((s) => (
              <span
                key={s.name}
                className="absolute -translate-x-1/2 text-center text-[11px] leading-tight sm:text-[12px]"
                style={{ left: `${(s.x / 560) * 100}%` }}
              >
                <span className="block whitespace-nowrap font-bold">{s.name}</span>
                <span className="block text-pencil">{s.date}</span>
              </span>
            ))}
          </div>
        </div>

        <div className="mt-2 border-t border-rule px-4 py-3 sm:px-6">
          <div className="flex gap-1">
            {STAGES.map((a, i) => (
              <span
                key={a}
                title={STAGE_LABEL[a]}
                className={cx(
                  "h-1.5 flex-1 rounded-full transition-colors duration-500",
                  i < stage || done ? "bg-brand" : i === stage ? "breathe bg-mark" : "bg-rule",
                )}
              />
            ))}
          </div>
          <div className="mt-2 min-h-[2.6em] text-[13px] leading-snug">
            <AnimatePresence mode="wait">
              <motion.p
                key={beat}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.25 }}
                className="flex items-start gap-2"
              >
                <span className="shrink-0 font-bold text-brand">{STAGE_LABEL[STAGES[stage]]}</span>
                <span className="text-pencil">{BEATS[beat].line}</span>
              </motion.p>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  );
}
