import { api } from "../api";

const base =
  "inline-flex items-center gap-1.5 rounded-lg border border-rule bg-paper px-3 py-2 text-[13px] font-semibold text-ink transition hover:border-brand hover:text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" aria-hidden>
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Keep the verified report: a Markdown file, or a print-ready page to save as PDF. */
export function ExportActions({ id }: { id: string }) {
  return (
    <div className="flex shrink-0 flex-wrap gap-2">
      <a className={base} href={api.reportUrl(id, "md")} download>
        <Icon d="M8 2.5v8m0 0-3-3m3 3 3-3M3 13.5h10" />
        Markdown
      </a>
      <a className={base} href={`${api.reportUrl(id, "html")}?print`} target="_blank" rel="noopener">
        <Icon d="M4.5 6V2.5h7V6M4.5 11.5h-2v-5h11v5h-2M4.5 9.5h7v4h-7z" />
        Save as PDF
      </a>
    </div>
  );
}
