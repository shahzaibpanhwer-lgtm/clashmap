import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";
import { useWidth } from "./ClashMap";
import { cx, EASE, Stamp, TypeLabel } from "./ui";

/**
 * The start page's picture: two real passages from the sample set, marked up
 * the way the agents do it. First a genuine clash the verifier confirms, then
 * an apparent one it explains away. Quotes are verbatim from the sample files.
 */
const SCENES = [
  {
    type: "NUMERIC" as const,
    verdict: "confirmed" as const,
    note: "Same quantity, same year, $550/oz apart.",
    left: {
      source: "Aurum Capital Research",
      date: "14 Jan 2026",
      before: "Gold enters 2027 with the strongest structural bid we have seen in a decade. ",
      quote: "We forecast gold averaging $3,450/oz in 2027",
      after: ", with a year-end peak near $3,700/oz.",
    },
    right: {
      source: "Northbridge Research",
      date: "3 Mar 2026",
      before: "We are constructive on gold but well below consensus on price. ",
      quote: "Our 2027 average gold price forecast is $2,900/oz.",
      after: "",
    },
  },
  {
    type: "TEMPORAL" as const,
    verdict: "explained" as const,
    note: "The newer source cites the March cut: an update, not a clash.",
    left: {
      source: "Aurum Capital Research",
      date: "14 Jan 2026",
      before: "Real yields should fall through the second half, which has historically been the single most reliable driver of gold returns. ",
      quote: "For end-2026 we see the fed funds rate finishing at 4.25%.",
      after: "",
    },
    right: {
      source: "Meridian Global Advisors",
      date: "22 Jun 2026",
      before: "",
      quote: "Following the March cut, we now see the fed funds rate ending 2026 at 3.75%.",
      after: " This replaces our January projection of 4.25%, which was published before the March meeting.",
    },
  },
];

/** ms at which each beat of a scene starts: text, left mark, right mark, arc, ruling, next. */
const BEATS = [0, 700, 1300, 1900, 3300, 7600];

function Sheet({ side, marked }: { side: (typeof SCENES)[number]["left"]; marked: boolean }) {
  return (
    <div className="min-w-0 rounded-2xl bg-wash p-5 sm:p-6">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <span className="text-[14px] font-bold">{side.source}</span>
        <span className="shrink-0 text-[13px] text-pencil">{side.date}</span>
      </div>
      <p className="text-[16px] leading-[1.65] text-ink/85">
        {side.before}
        {marked ? <mark className="quote" style={{ ["--sweep-delay" as string]: "0s" }}>{side.quote}</mark> : <span>{side.quote}</span>}
        {side.after}
      </p>
    </div>
  );
}

export function Specimen() {
  const reduce = useReducedMotion();
  const [scene, setScene] = useState(0);
  const [beat, setBeat] = useState(reduce ? 4 : 0);
  const [box, W] = useWidth<HTMLDivElement>();

  useEffect(() => {
    if (reduce) return;
    const timers = BEATS.slice(1).map((ms, i) =>
      window.setTimeout(() => {
        if (i + 1 === BEATS.length - 1) {
          setScene((s) => (s + 1) % SCENES.length);
          setBeat(0);
        } else setBeat(i + 1);
      }, ms),
    );
    return () => timers.forEach(clearTimeout);
  }, [scene, reduce]);

  const s = SCENES[scene];
  const ruled = beat >= 4;
  const explained = ruled && s.verdict === "explained";
  const wide = W >= 640;
  const arcH = 96;
  const x1 = W * 0.25;
  const x2 = W * 0.75;
  const arc = `M ${x1} ${arcH} C ${x1} ${arcH - 118}, ${x2} ${arcH - 118}, ${x2} ${arcH}`;

  return (
    <div ref={box} className="relative" aria-label="Example: how ClashMap marks up two sources">
      <AnimatePresence mode="wait">
        <motion.div
          key={scene}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.4 }}
        >
          {wide && (
            <svg width={W} height={arcH} className="block overflow-visible" aria-hidden>
              {beat >= 3 && (
                <motion.path
                  key={explained ? "explained" : "clash"}
                  d={arc}
                  fill="none"
                  stroke={explained ? "var(--color-steel)" : "var(--color-clash)"}
                  strokeWidth={explained ? 2 : 3}
                  strokeLinecap="round"
                  strokeDasharray={explained ? "0.5 7" : undefined}
                  className={!ruled ? "arc-checking" : undefined}
                  initial={!ruled && !reduce ? { pathLength: 0 } : { opacity: 0 }}
                  animate={!ruled ? { pathLength: 1 } : { opacity: 1 }}
                  transition={{ duration: 0.8, ease: EASE }}
                />
              )}
              {[x1, x2].map((cx_) => (
                <circle key={cx_} cx={cx_} cy={arcH} r={5} fill="var(--color-ink)" />
              ))}
            </svg>
          )}

          <div className={cx("pointer-events-none flex flex-col items-center gap-2 text-center", wide ? "absolute inset-x-0 top-0 h-[62px] justify-start" : "mb-4")}>
            <AnimatePresence>
              {beat >= 3 && (
                <motion.div
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  className="flex items-center gap-3 rounded-full bg-paper px-3 py-1"
                >
                  <TypeLabel type={s.type} standing={!explained} />
                  <Stamp state={ruled ? s.verdict : "checking"} />
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
            <Sheet side={s.left} marked={beat >= 1} />
            <Sheet side={s.right} marked={beat >= 2} />
          </div>

          <p className="mt-4 min-h-[1.6em] text-center text-[15px] font-semibold">
            <AnimatePresence mode="wait">
              {ruled && (
                <motion.span key={s.note} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                  {s.note}
                </motion.span>
              )}
            </AnimatePresence>
          </p>
        </motion.div>
      </AnimatePresence>
      <div className="mt-2 flex justify-center gap-2" aria-hidden>
        {SCENES.map((_, i) => (
          <span key={i} className={cx("h-1.5 rounded-full transition-all duration-500", i === scene ? "w-6 bg-brand" : "w-1.5 bg-rule")} />
        ))}
      </div>
    </div>
  );
}
