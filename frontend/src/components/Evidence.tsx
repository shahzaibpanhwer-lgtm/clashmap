import { useState } from "react";
import { evidenceColumns, highlightQuote, sourceName } from "../logic";
import type { Claim, DocumentMeta, Finding, IngestedDocument, Paragraph } from "../types";
import { cx } from "./ui";

function Highlighted({ paragraph, claim }: { paragraph: Paragraph; claim: Claim }) {
  const { segments } = highlightQuote(paragraph, claim.quote, claim.char_start, claim.char_end);
  return (
    <>
      {segments.map((s, i) => (s.mark ? <mark key={i} className="quote">{s.text}</mark> : <span key={i}>{s.text}</span>))}
    </>
  );
}

function Facets({ claim }: { claim: Claim }) {
  const facets: string[] = [];
  if (claim.norm_value != null && claim.norm_unit) facets.push(`${claim.norm_value.toLocaleString()} ${claim.norm_unit.replace(/_/g, " ")}`);
  if (claim.time_ref) facets.push(claim.time_ref);
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {facets.map((f) => (
        <span key={f} className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">{f}</span>
      ))}
      {claim.conditions && (
        <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[11px] text-sky-800 ring-1 ring-inset ring-sky-600/20">
          if: {claim.conditions}
        </span>
      )}
    </div>
  );
}

function EvidenceItem({ claim, paragraph, document }: { claim: Claim; paragraph: Paragraph | null; document: IngestedDocument | null }) {
  const [context, setContext] = useState(false);
  const around = (offset: number) =>
    document?.paragraphs.find((p) => p.paragraph_index === claim.paragraph_index + offset) ?? null;
  const before = around(-1);
  const after = around(1);

  return (
    <div className="text-sm leading-relaxed">
      {context && before && <p className="mb-2 text-slate-400">{before.text}</p>}
      {paragraph ? (
        <p className="text-slate-700"><Highlighted paragraph={paragraph} claim={claim} /></p>
      ) : (
        <p className="text-slate-700"><mark className="quote">{claim.quote}</mark></p>
      )}
      {context && after && <p className="mt-2 text-slate-400">{after.text}</p>}
      <Facets claim={claim} />
      <div className="mt-2 flex items-center gap-3 text-[11px] text-slate-400">
        <span>
          ¶ {claim.paragraph_index}
          {claim.char_start != null && ` · chars ${claim.char_start}–${claim.char_end}`}
        </span>
        {(before || after) && (
          <button type="button" onClick={() => setContext((v) => !v)} className="text-indigo-600 hover:underline">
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
  return (
    <div className={cx("grid gap-px overflow-hidden rounded-lg bg-slate-200", columns.length > 1 ? "md:grid-cols-2" : "", columns.length > 2 ? "xl:grid-cols-3" : "")}>
      {columns.map(({ meta, items }) => (
        <div key={meta.doc_id} className="bg-slate-50/70 p-4">
          <div className="mb-2 flex items-baseline justify-between gap-2">
            <span className="text-sm font-semibold text-slate-800">{sourceName(meta)}</span>
            <span className="shrink-0 text-xs text-slate-500">{meta.published ?? "undated"}</span>
          </div>
          <div className="space-y-4">
            {items.map((item) => (
              <EvidenceItem key={item.claim.claim_id} {...item} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
