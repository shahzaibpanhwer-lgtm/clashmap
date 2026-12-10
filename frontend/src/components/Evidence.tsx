import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { evidenceColumns, highlightQuote, sourceName } from "../logic";
import type { Claim, DocumentMeta, Finding, IngestedDocument, Paragraph } from "../types";
import { prettyDate } from "./ClashMap";
import { cx, EASE } from "./ui";

function Highlighted({ paragraph, claim, delay }: { paragraph: Paragraph; claim: Claim; delay: number }) {
  const { segments } = highlightQuote(paragraph, claim.quote, claim.char_start, claim.char_end);
  return (
    <>
      {segments.map((s, i) =>
        s.mark ? (
          <mark key={i} className="quote" style={{ ["--sweep-delay" as string]: `${delay}s` }}>
            {s.text}
          </mark>
        ) : (
          <span key={i}>{s.text}</span>
        ),
      )}
    </>
  );
}

function Facets({ claim }: { claim: Claim }) {
  const facets: string[] = [];
  if (claim.norm_value != null && claim.norm_unit)
    facets.push(`${claim.norm_value.toLocaleString()} ${claim.norm_unit.replace(/_/g, " ")}`);
  if (claim.time_ref) facets.push(claim.time_ref);
  if (!facets.length && !claim.conditions) return null;
  return (
    <div className="mt-3 flex flex-wrap gap-1.5 text-[13px]">
      {facets.map((f) => (
        <span key={f} className="rounded-md bg-paper px-2 py-0.5 font-semibold text-ink ring-1 ring-rule tabular-nums">
          {f}
        </span>
      ))}
      {claim.conditions && (
        <span className="rounded-md bg-paper px-2 py-0.5 text-steel ring-1 ring-steel/40">
          {/^(if|should|when|unless|assuming)\b/i.test(claim.conditions) ? (
            claim.conditions
          ) : (
            <>
              <span className="font-bold">If</span> {claim.conditions}
            </>
          )}
        </span>
      )}
    </div>
  );
}

function EvidenceItem({
  claim,
  paragraph,
  document,
  delay,
}: {
  claim: Claim;
  paragraph: Paragraph | null;
  document: IngestedDocument | null;
  delay: number;
}) {
  const [context, setContext] = useState(false);
  const around = (offset: number) =>
    document?.paragraphs.find((p) => p.paragraph_index === claim.paragraph_index + offset) ?? null;
  const before = around(-1);
  const after = around(1);
  const fold = { initial: { height: 0, opacity: 0 }, animate: { height: "auto", opacity: 1 }, exit: { height: 0, opacity: 0 } };

  return (
    <div className="text-[15px] leading-[1.65]">
      <AnimatePresence initial={false}>
        {context && before && (
          <motion.p key="before" {...fold} transition={{ duration: 0.3, ease: EASE }} className="overflow-hidden pb-3 text-faint">
            {before.text}
          </motion.p>
        )}
      </AnimatePresence>
      <p className="text-ink/85">
        {paragraph ? (
          <Highlighted paragraph={paragraph} claim={claim} delay={delay} />
        ) : (
          <mark className="quote">{claim.quote}</mark>
        )}
      </p>
      <AnimatePresence initial={false}>
        {context && after && (
          <motion.p key="after" {...fold} transition={{ duration: 0.3, ease: EASE }} className="overflow-hidden pt-3 text-faint">
            {after.text}
          </motion.p>
        )}
      </AnimatePresence>
      <Facets claim={claim} />
      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-pencil">
        <span className="tabular-nums" title="Where the quote sits in the parsed document">
          Paragraph {claim.paragraph_index}
          {claim.char_start != null && `, characters ${claim.char_start}–${claim.char_end}`}
        </span>
        {(before || after) && (
          <button type="button" onClick={() => setContext((v) => !v)} className="font-semibold text-ink underline decoration-ink/25 underline-offset-4 hover:decoration-ink">
            {context ? "Hide context" : "Show context"}
          </button>
        )}
      </div>
    </div>
  );
}

/** Each source's own words, side by side, with the quote highlighted in place. */
export function EvidencePanel({
  finding,
  claims,
  metas,
  documents,
}: {
  finding: Finding;
  claims: Map<string, Claim>;
  metas: DocumentMeta[];
  documents: Map<string, IngestedDocument>;
}) {
  const columns = evidenceColumns(finding, claims, metas, documents);
  let n = 0;
  return (
    <div
      className={cx(
        "grid overflow-hidden rounded-2xl bg-wash",
        columns.length > 1 && "md:grid-cols-2 md:divide-x md:divide-rule",
        columns.length > 2 && "xl:grid-cols-3",
      )}
    >
      {columns.map(({ meta, items }, ci) => (
        <div key={meta.doc_id} className={cx("min-w-0 p-5", ci > 0 && "max-md:border-t max-md:border-rule")}>
          <div className="mb-3 flex items-baseline justify-between gap-3">
            <span className="text-[14px] font-bold text-ink">{sourceName(meta)}</span>
            <span className="shrink-0 text-[13px] text-pencil">{prettyDate(meta.published)}</span>
          </div>
          <div className="space-y-5">
            {items.map((item) => (
              <EvidenceItem key={item.claim.claim_id} {...item} delay={0.2 + 0.25 * n++} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
