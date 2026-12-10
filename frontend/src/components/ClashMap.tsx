import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { clashMapLayout, sourceName, type ArcState, type FindingBuckets, type MapArc } from "../logic";
import type { Claim, DocumentMeta, Finding } from "../types";
import { capital, CountUp, cx, EASE, findingAnchor, jumpTo } from "./ui";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-01-14" → "14 Jan 2026", without a timezone round-trip. */
export function prettyDate(iso: string | null): string {
  const m = iso?.match(/^(\d{4})-(\d{2})(?:-(\d{2}))?/);
  if (!m) return iso ?? "Undated";
  const month = MONTHS[Number(m[2]) - 1] ?? m[2];
  return m[3] ? `${Number(m[3])} ${month} ${m[1]}` : `${month} ${m[1]}`;
}

const STYLE: Record<ArcState, { stroke: string; width: number; dash?: string; className?: string; word: string }> = {
  clash: { stroke: "var(--color-clash)", width: 2.5, word: "Genuine contradiction" },
  checking: { stroke: "var(--color-clash)", width: 2, className: "arc-checking", word: "Being checked" },
  explained: { stroke: "var(--color-steel)", width: 2, dash: "0.5 6", word: "Explained by timing or conditions" },
  rejected: { stroke: "var(--color-faint)", width: 1.5, dash: "0.5 5", word: "Rejected as a false alarm" },
  agree: { stroke: "var(--color-ink)", width: 1.5, word: "Agreement" },
};

export function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setWidth(el.clientWidth));
    observer.observe(el);
    setWidth(el.clientWidth);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

interface Geometry {
  d: string;
  peakX: number;
  peakY: number;
}

/** The map: sources along a time axis, contradictions above, agreements below. */
function MapDrawing({
  metas,
  findings,
  claims,
  focus,
  judged,
}: {
  metas: DocumentMeta[];
  findings: Finding[];
  claims: Map<string, Claim>;
  focus: ArcState | null;
  judged: boolean;
}) {
  const reduce = useReducedMotion();
  const [box, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<MapArc | null>(null);
  const { nodes, arcs } = useMemo(() => clashMapLayout(metas, findings, claims), [metas, findings, claims]);

  const narrow = W < 560;
  const above = narrow ? 150 : 200;
  const hasBelow = arcs.some((a) => a.side === "below");
  const below = hasBelow ? (narrow ? 56 : 72) : 8;
  const axisY = above + 14;
  const H = axisY + below + 6;
  const margin = narrow ? 22 : 40;
  const x = (i: number) => (nodes.length < 2 ? W / 2 : margin + (i * (W - 2 * margin)) / (nodes.length - 1));

  const geometry = (arc: MapArc): Geometry => {
    const x1 = x(arc.from);
    const x2 = x(arc.to);
    const span = x2 - x1;
    const h =
      arc.side === "above"
        ? Math.min(above - 6, span * (narrow ? 0.34 : 0.26) + arc.level * (narrow ? 20 : 28))
        : Math.min(below - 6, span * 0.1 + arc.level * 13);
    const k = (h * 4) / 3;
    const dir = arc.side === "above" ? -1 : 1;
    return {
      d: `M ${x1} ${axisY} C ${x1} ${axisY + dir * k}, ${x2} ${axisY + dir * k}, ${x2} ${axisY}`,
      peakX: (x1 + x2) / 2,
      peakY: axisY + dir * h,
    };
  };

  const dimmed = (arc: MapArc) =>
    (hover && hover.findingId !== arc.findingId) || (!hover && focus !== null && arc.state !== focus);

  return (
    <div ref={box} className="relative select-none">
      {W > 0 && (
        <svg width={W} height={H} className="block overflow-visible" role="img" aria-label="Clash map of the sources">
          <line x1={x(0)} x2={x(nodes.length - 1)} y1={axisY} y2={axisY} stroke="var(--color-rule)" strokeWidth={1} />
          <AnimatePresence>
            {arcs.map((arc) => {
              const s = STYLE[arc.state];
              const g = geometry(arc);
              const solid = !s.dash && !s.className;
              return (
                <motion.g
                  key={`${arc.key}:${arc.state}`}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: dimmed(arc) ? 0.12 : 1 }}
                  exit={{ opacity: 0, transition: { duration: 0.25 } }}
                  transition={{ duration: 0.3 }}
                >
                  <motion.path
                    d={g.d}
                    fill="none"
                    stroke={s.stroke}
                    strokeWidth={s.width}
                    strokeLinecap="round"
                    strokeDasharray={s.dash}
                    className={s.className}
                    initial={solid && !reduce ? { pathLength: 0 } : false}
                    animate={solid ? { pathLength: 1 } : undefined}
                    transition={{ duration: 0.9, ease: EASE, delay: arc.level * 0.08 }}
                  />
                  <path
                    d={g.d}
                    fill="none"
                    stroke="transparent"
                    strokeWidth={14}
                    className="cursor-pointer"
                    tabIndex={0}
                    role="button"
                    aria-label={`${capital(arc.subject)}: ${s.word}`}
                    onMouseEnter={() => setHover(arc)}
                    onMouseLeave={() => setHover(null)}
                    onFocus={() => setHover(arc)}
                    onBlur={() => setHover(null)}
                    onClick={() => jumpTo(findingAnchor(arc.findingId))}
                    onKeyDown={(e) => e.key === "Enter" && jumpTo(findingAnchor(arc.findingId))}
                  />
                </motion.g>
              );
            })}
          </AnimatePresence>
          {nodes.map((n, i) => (
            <g key={n.meta.doc_id}>
              <circle cx={x(i)} cy={axisY} r={7} fill="var(--color-paper)" />
              <circle cx={x(i)} cy={axisY} r={4.5} fill="var(--color-ink)" />
            </g>
          ))}
          {!judged && (
            <text
              x={W / 2}
              y={axisY - 40}
              textAnchor="middle"
              className="fill-faint text-[13px]"
              style={{ paintOrder: "stroke", stroke: "var(--color-paper)", strokeWidth: 4 }}
            >
              Arcs appear here as the judge compares claims across sources
            </text>
          )}
        </svg>
      )}

      {W > 0 && (
        <div className="relative mt-2" style={{ height: narrow ? 84 : 60 }}>
          {nodes.map((n, i) => {
            const edge = nodes.length > 1 && (i === 0 ? "left" : i === nodes.length - 1 ? "right" : null);
            // Each label may use half the gap to each neighbour, so labels never meet.
            const spacing = nodes.length > 1 ? (W - 2 * margin) / (nodes.length - 1) : W;
            const pad = margin - 4;
            const width = Math.min(240, edge ? spacing / 2 + pad - 6 : spacing - 12);
            return (
              <div
                key={n.meta.doc_id}
                className={cx("absolute top-0 text-[13px] leading-snug", edge === "right" ? "text-right" : edge === "left" ? "text-left" : "text-center")}
                style={{
                  left: x(i),
                  width,
                  transform: edge === "left" ? `translateX(-${pad}px)` : edge === "right" ? `translateX(calc(-100% + ${pad}px))` : "translateX(-50%)",
                }}
              >
                <p className="font-bold text-ink">{sourceName(n.meta)}</p>
                <p className="text-pencil">{prettyDate(n.meta.published)}</p>
              </div>
            );
          })}
        </div>
      )}

      <AnimatePresence>
        {hover && W > 0 && (
          <motion.div
            key={hover.key}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            className="pointer-events-none absolute z-10 max-w-[260px] rounded-lg bg-ink px-3 py-2 text-[13px] text-paper shadow-lg"
            style={{
              left: Math.min(Math.max(geometry(hover).peakX, 130), W - 130),
              top: geometry(hover).peakY + (hover.side === "above" ? -12 : 12),
              transform: `translate(-50%, ${hover.side === "above" ? "-100%" : "0"})`,
            }}
          >
            <p className="font-bold">{capital(hover.subject)}</p>
            <p className="text-paper/70">{STYLE[hover.state].word}. Click for the evidence.</p>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Swatch({ state }: { state: ArcState }) {
  const s = STYLE[state];
  return (
    <svg width="34" height="14" className="shrink-0" aria-hidden>
      <path
        d="M 2 12 C 2 0, 32 0, 32 12"
        fill="none"
        stroke={s.stroke}
        strokeWidth={s.width}
        strokeLinecap="round"
        strokeDasharray={s.dash ?? (state === "checking" ? "4 4" : undefined)}
      />
    </svg>
  );
}

/** The map with its key: each row is a count, a line style, and a jump to its section. */
export function ClashMapPanel({
  metas,
  findings,
  claims,
  buckets,
  verifierRan,
  judged,
}: {
  metas: DocumentMeta[];
  findings: Finding[];
  claims: Map<string, Claim>;
  buckets: FindingBuckets;
  verifierRan: boolean;
  judged: boolean;
}) {
  const [focus, setFocus] = useState<ArcState | null>(null);
  const rows: { state: ArcState; value: number; label: string; target: string }[] = [
    {
      state: verifierRan || !judged ? "clash" : "checking",
      value: buckets.contradictions.length,
      label: verifierRan ? "Genuine contradictions" : judged ? "Possible contradictions, being checked" : "Contradictions",
      target: "contradictions",
    },
    { state: "explained", value: buckets.explained.length, label: "Explained by timing or conditions", target: "explained" },
    { state: "rejected", value: buckets.rejected.length, label: "Rejected as false alarms", target: "rejected" },
    { state: "agree", value: buckets.consensus.length, label: "Points of agreement", target: "consensus" },
  ];

  return (
    <div className="grid gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,2.1fr)_minmax(0,1fr)]">
      <MapDrawing metas={metas} findings={findings} claims={claims} focus={focus} judged={judged} />
      <ul className="grid content-start gap-1 sm:grid-cols-2 lg:grid-cols-1">
        {rows.map((r) => (
          <li key={r.target}>
            <button
              type="button"
              onMouseEnter={() => setFocus(r.state)}
              onMouseLeave={() => setFocus(null)}
              onFocus={() => setFocus(r.state)}
              onBlur={() => setFocus(null)}
              onClick={() => r.value && jumpTo(r.target)}
              className={cx(
                "flex w-full items-center gap-4 rounded-xl px-3 py-2.5 text-left transition hover:bg-wash",
                !r.value && "opacity-45",
              )}
            >
              <CountUp
                value={r.value}
                className={cx(
                  "w-12 shrink-0 text-[40px] font-extrabold leading-none tracking-[-0.03em]",
                  r.state === "clash" || r.state === "checking" ? "text-clash" : r.state === "explained" ? "text-steel" : "text-ink",
                )}
              />
              <span className="flex min-w-0 flex-col gap-0.5">
                <Swatch state={r.state} />
                <span className="text-[14px] font-semibold leading-snug text-ink">{r.label}</span>
              </span>
            </button>
          </li>
        ))}
        <li className="px-3 pt-2 text-[13px] text-pencil">
          {buckets.unique.length > 0 && <>{buckets.unique.length} more points are raised by one source only. </>}
          Hover an arc for its subject; click it for the evidence.
        </li>
      </ul>
    </div>
  );
}
