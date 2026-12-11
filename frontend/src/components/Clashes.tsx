import { motion } from "motion/react";
import { useEffect, useRef } from "react";
import { rulingState, sourceName, type FindingBuckets, type RulingState } from "../logic";
import type { Claim, DocumentMeta, Finding, IngestedDocument } from "../types";
import { FindingCard } from "./FindingCard";
import { capital, cx, EASE, Pct, TypeLabel } from "./ui";

export type ClashView = "contradictions" | "explained" | "rejected";

const TABS: { view: ClashView; label: string; bucket: keyof FindingBuckets; tone: string }[] = [
  { view: "contradictions", label: "Genuine", bucket: "contradictions", tone: "text-clash" },
  { view: "explained", label: "Explained", bucket: "explained", tone: "text-steel" },
  { view: "rejected", label: "Rejected", bucket: "rejected", tone: "text-pencil" },
];

const RULING_WORD: Record<RulingState, string> = {
  confirmed: "Confirmed",
  explained: "Explained",
  rejected: "Rejected",
  checking: "Being checked",
  unverified: "Unverified",
};

const RULING_DOT: Record<RulingState, string> = {
  confirmed: "bg-clash",
  explained: "bg-steel",
  rejected: "bg-faint",
  checking: "bg-mark breathe",
  unverified: "bg-faint",
};

const EMPTY: Record<ClashView, (judged: boolean, verifierRan: boolean) => string> = {
  contradictions: (judged, ran) =>
    !judged
      ? "Candidates appear here as soon as the judge has ruled."
      : ran
        ? "No genuine contradictions between these sources."
        : "The judge found no candidate contradictions.",
  explained: (_, ran) => (ran ? "The verifier explained none of the candidates away." : "Waiting for the verifier."),
  rejected: (_, ran) => (ran ? "The verifier rejected no candidates as false alarms." : "Waiting for the verifier."),
};

/** Contradiction candidates as a list beside the selected one's evidence. */
export function Clashes({
  view,
  selectedId,
  onSelect,
  buckets,
  verifierRan,
  judged,
  claims,
  metas,
  documents,
}: {
  view: ClashView;
  selectedId: string | null;
  onSelect: (view: ClashView, findingId: string | null) => void;
  buckets: FindingBuckets;
  verifierRan: boolean;
  judged: boolean;
  claims: Map<string, Claim>;
  metas: DocumentMeta[];
  documents: Map<string, IngestedDocument>;
}) {
  const list = buckets[TABS.find((t) => t.view === view)!.bucket];
  const selected = list.find((f) => f.finding_id === selectedId) ?? list[0] ?? null;
  const names = new Map(metas.map((m) => [m.doc_id, sourceName(m)]));
  const detail = useRef<HTMLDivElement>(null);
  const picked = useRef(false);

  // On a phone the detail sits below the list: bring it into view on a tap.
  useEffect(() => {
    if (!picked.current || !detail.current) return;
    picked.current = false;
    if (window.matchMedia("(max-width: 1023px)").matches) {
      detail.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [selected?.finding_id]);

  const sourcesOf = (f: Finding) =>
    [...new Set(f.claim_ids.map((id) => claims.get(id)?.doc_id).filter(Boolean) as string[])]
      .map((d) => names.get(d) ?? d)
      .join(" vs ");

  return (
    <div className="space-y-4">
      <div role="tablist" className="inline-flex rounded-full border border-rule bg-paper p-1">
        {TABS.map((t) => {
          const n = buckets[t.bucket].length;
          const active = t.view === view;
          return (
            <button
              key={t.view}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => onSelect(t.view, null)}
              className={cx(
                "relative rounded-full px-4 py-1.5 text-[14px] font-semibold transition",
                active ? "text-paper" : "text-ink hover:bg-wash",
              )}
            >
              {active && (
                <motion.span
                  layoutId="clash-tab"
                  className="absolute inset-0 rounded-full bg-brand"
                  transition={{ duration: 0.35, ease: EASE }}
                />
              )}
              <span className="relative">
                {t.view === "contradictions" && !verifierRan ? "Candidates" : t.label} <span className={cx("tabular-nums", active ? "text-paper/70" : t.tone)}>{n}</span>
              </span>
            </button>
          );
        })}
      </div>

      {list.length === 0 ? (
        <p className="rounded-2xl border border-rule bg-paper px-6 py-10 text-[15px] text-pencil">
          {EMPTY[view](judged, verifierRan)}
        </p>
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-[minmax(0,320px)_minmax(0,1fr)]">
          <ul className="space-y-1.5 lg:sticky lg:top-4" aria-label="Candidates">
            {list.map((f) => {
              const state = rulingState(f, verifierRan);
              const active = f.finding_id === selected?.finding_id;
              return (
                <motion.li key={f.finding_id} layout="position" transition={{ duration: 0.4, ease: EASE }}>
                  <button
                    type="button"
                    aria-current={active}
                    onClick={() => {
                      picked.current = true;
                      onSelect(view, f.finding_id);
                    }}
                    className={cx(
                      "w-full rounded-xl border px-4 py-3 text-left transition",
                      active ? "border-brand bg-paper shadow-[0_1px_0_var(--color-brand)]" : "border-transparent hover:bg-paper",
                    )}
                  >
                    <span className="flex items-center gap-2 text-[12px]">
                      <span className={cx("h-2 w-2 shrink-0 rounded-full", RULING_DOT[state])} />
                      <span className="font-semibold text-pencil">{RULING_WORD[state]}</span>
                      <TypeLabel type={f.contradiction_type} standing={state !== "explained" && state !== "rejected"} />
                      <span className="ml-auto font-semibold text-pencil">
                        <Pct value={f.confidence} />
                      </span>
                    </span>
                    <span className="mt-1 block text-[15px] font-bold leading-snug">{capital(f.subject)}</span>
                    <span className="mt-0.5 block truncate text-[13px] text-pencil">{sourcesOf(f)}</span>
                  </button>
                </motion.li>
              );
            })}
          </ul>

          <div ref={detail} className="scroll-mt-4 rounded-2xl border border-rule bg-paper p-5 sm:p-7">
            {selected && (
              <FindingCard
                key={selected.finding_id}
                finding={selected}
                verifierRan={verifierRan}
                claims={claims}
                metas={metas}
                documents={documents}
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
