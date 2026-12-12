import { AnimatePresence, motion } from "motion/react";
import { useMemo, useState } from "react";
import { api } from "../api";
import { exampleAnswer } from "../logic";
import type { AnswerCheck, CheckedItem, CheckStatus, CoverageItem, DocumentMeta, Finding } from "../types";
import { cx, EASE, Spinner } from "./ui";

const VERDICT: Record<CheckStatus, { label: string; help: string; badge: string; card: string }> = {
  not_found: {
    label: "Not in the sources",
    help: "No source says this.",
    badge: "bg-clash text-paper",
    card: "border-clash/40 bg-[color-mix(in_srgb,var(--color-clash)_5%,var(--color-paper))]",
  },
  wrong_source: {
    label: "Wrong source",
    help: "It is in the sources, but not in the one the answer credits.",
    badge: "bg-mark text-ink",
    card: "border-mark bg-[color-mix(in_srgb,var(--color-mark)_12%,var(--color-paper))]",
  },
  reworded: {
    label: "Reworded",
    help: "Presented as a quote, but the source says it differently.",
    badge: "bg-steel text-paper",
    card: "border-steel/40 bg-[color-mix(in_srgb,var(--color-steel)_6%,var(--color-paper))]",
  },
  verbatim: {
    label: "In the source",
    help: "Word for word, in the source the answer names.",
    badge: "bg-agree/12 text-agree",
    card: "border-rule bg-paper",
  },
};

const ORDER: CheckStatus[] = ["not_found", "wrong_source", "reworded", "verbatim"];

/**
 * Check an AI answer: paste what ChatGPT, Gemini or NotebookLM said about these
 * same documents, and every quote and figure in it is looked up in the
 * sources. Deterministic: no model is asked, so the check itself cannot
 * hallucinate.
 */
export function CheckPanel({ id, findings, metas }: { id: string; findings: Finding[]; metas: DocumentMeta[] }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnswerCheck | null>(null);
  const [showVerified, setShowVerified] = useState(false);
  const example = useMemo(() => exampleAnswer(findings, metas), [findings, metas]);

  async function run(answer: string) {
    if (answer.trim().length < 10 || busy) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api.check(id, answer));
      setShowVerified(false);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const sorted = result ? [...result.items].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)) : [];
  const flagged = sorted.filter((i) => i.status !== "verbatim");
  const verified = sorted.filter((i) => i.status === "verbatim");

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-rule bg-paper p-5 sm:p-6">
        <h2 className="text-[18px] font-bold tracking-[-0.01em]">Check an AI answer</h2>
        <p className="mt-1 max-w-[72ch] text-[14px] text-pencil">
          Gave these same {metas.length} documents to ChatGPT, Gemini or NotebookLM? Paste its answer. Every quote and
          every figure in it is looked up in the sources, credited to the source the answer names. No model is involved
          in the check, so the check cannot make things up.
        </p>
        <label className="sr-only" htmlFor="check-input">The answer to check</label>
        <textarea
          id="check-input"
          rows={8}
          value={text}
          maxLength={60000}
          onChange={(e) => setText(e.target.value)}
          placeholder={'Paste the other assistant’s answer here. Tables and bullet lists are fine: a quote under a "Halden" column is checked against Halden.'}
          className="mt-4 w-full resize-y rounded-xl border border-rule bg-paper px-4 py-3 font-mono text-[13px] leading-relaxed outline-none transition placeholder:font-sans placeholder:text-faint focus:border-brand focus:ring-2 focus:ring-brand/20"
        />
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => void run(text)}
            disabled={busy || text.trim().length < 10}
            className="inline-flex h-11 items-center justify-center gap-2 rounded-xl bg-brand px-5 text-[15px] font-semibold text-paper transition hover:bg-brand/85 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy ? <Spinner /> : "Check every quote and figure"}
          </button>
          {example && (
            <button
              type="button"
              onClick={() => {
                setText(example);
                void run(example);
              }}
              className="rounded-full border border-rule bg-wash px-3.5 py-1.5 text-[13px] text-ink/80 transition hover:border-brand hover:text-brand"
            >
              Try an example with 3 planted mistakes
            </button>
          )}
        </div>
        {error && <p className="mt-3 text-[14px] text-clash">{error}</p>}
      </section>

      <AnimatePresence mode="wait">
        {result && (
          <motion.div
            key={JSON.stringify(result.counts) + result.items.length}
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, ease: EASE }}
            className="space-y-4"
          >
            {result.coverage && result.coverage.length > 0 && (
              <Coverage coverage={result.coverage} findings={findings} metas={metas} />
            )}

            <h3 className="pt-2 text-[16px] font-bold">Is what it says in the sources?</h3>
            <Scoreboard result={result} />

            {result.items.length === 0 && (
              <p className="rounded-2xl border border-rule bg-paper p-5 text-[14px] text-pencil">
                No quotes or figures found to check. Quotes need double quotation marks and at least three words.
              </p>
            )}

            {flagged.length > 0 && (
              <ul className="space-y-3">
                {flagged.map((item, i) => (
                  <ItemCard key={`f${i}`} item={item} sources={result.sources} />
                ))}
              </ul>
            )}
            {result.items.length > 0 && flagged.length === 0 && (
              <p className="rounded-2xl border border-agree/30 bg-[color-mix(in_srgb,var(--color-agree)_7%,var(--color-paper))] p-5 text-[15px] font-semibold text-agree">
                Every quote and figure checked out. This answer is grounded in the sources it names.
              </p>
            )}

            {verified.length > 0 && (
              <div>
                <button
                  type="button"
                  onClick={() => setShowVerified((v) => !v)}
                  className="text-[14px] font-semibold text-ink underline decoration-ink/25 underline-offset-4 hover:decoration-ink"
                >
                  {showVerified ? "Hide" : "Show"} the {verified.length} that checked out
                </button>
                {showVerified && (
                  <ul className="mt-3 grid gap-3 md:grid-cols-2">
                    {verified.map((item, i) => (
                      <ItemCard key={`v${i}`} item={item} sources={result.sources} compact />
                    ))}
                  </ul>
                )}
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Scoreboard({ result }: { result: AnswerCheck }) {
  const total = result.items.length;
  return (
    <section className="grid grid-cols-2 gap-3 xl:grid-cols-4" aria-label="Check results">
      {ORDER.map((s) => (
        <div key={s} className={cx("rounded-2xl border p-4", VERDICT[s].card)}>
          <p className="text-[28px] font-extrabold tabular-nums leading-none">
            {result.counts[s] ?? 0}
            <span className="ml-1 text-[14px] font-semibold text-pencil">/ {total}</span>
          </p>
          <p className="mt-2 text-[13px] font-bold">{VERDICT[s].label}</p>
          <p className="text-[12px] leading-snug text-pencil">{VERDICT[s].help}</p>
        </div>
      ))}
    </section>
  );
}

function ItemCard({ item, sources, compact = false }: { item: CheckedItem; sources: Record<string, string>; compact?: boolean }) {
  const v = VERDICT[item.status];
  const named = item.named_docs.map((d) => sources[d] ?? d).join(" or ");
  const found = item.found_doc ? sources[item.found_doc] ?? item.found_doc : null;
  return (
    <li className={cx("rounded-xl border px-4 py-3", v.card)}>
      <p className="flex flex-wrap items-center gap-2 text-[12px]">
        <span className={cx("rounded-full px-2.5 py-0.5 font-bold", v.badge)}>{v.label}</span>
        <span className="font-semibold uppercase tracking-[0.06em] text-faint">{item.kind}</span>
        {named && <span className="text-pencil">credited to {named}</span>}
      </p>
      <p className={cx("mt-2 leading-relaxed", compact ? "text-[14px]" : "text-[15px] font-semibold")}>
        {item.kind === "quote" ? `“${item.text}”` : item.text}
      </p>
      {!compact && item.kind === "figure" && (
        <p className="mt-1 text-[13px] text-pencil">in: {item.line}</p>
      )}
      {!compact && item.status !== "verbatim" && (
        <div className="mt-3 rounded-lg border border-rule bg-paper px-3 py-2">
          {item.source_text && found ? (
            <>
              <p className="text-[12px] font-bold text-pencil">
                {item.status === "reworded" ? "What the source actually says" : "Where it really is"} · {found}
                {item.paragraph_index !== null && ` · ¶ ${item.paragraph_index + 1}`}
              </p>
              <p className="mt-1 text-[14px] leading-relaxed">
                <Marked text={item.source_text} part={item.kind === "quote" && item.status === "wrong_source" ? item.text : null} />
              </p>
            </>
          ) : (
            <p className="text-[13px] text-pencil">No sentence in any of the sources says this.</p>
          )}
        </div>
      )}
      {compact && found && (
        <p className="mt-1 text-[12px] text-pencil">
          {found}
          {item.paragraph_index !== null && ` · ¶ ${item.paragraph_index + 1}`}
        </p>
      )}
    </li>
  );
}

/** The source text, with just the quoted part marked when it can be found. */
function Marked({ text, part }: { text: string; part: string | null }) {
  const needle = part?.replace(/^[\s"“”']+|[\s"“”'.,;:]+$/g, "").toLowerCase();
  const at = needle ? text.toLowerCase().indexOf(needle) : -1;
  if (!needle || at < 0) return <mark className="rounded-sm bg-mark px-0.5 text-ink">{text}</mark>;
  return (
    <>
      {text.slice(0, at)}
      <mark className="rounded-sm bg-mark px-0.5 text-ink">{text.slice(at, at + needle.length)}</mark>
      {text.slice(at + needle.length)}
    </>
  );
}

/**
 * The other half of checking an answer: what it left out. Each contradiction
 * ClashMap verified that the answer never mentions is shown with its evidence,
 * and each apparent clash ClashMap explained away that the answer does mention
 * is shown with the reason, in case the answer called it a contradiction.
 */
function Coverage({ coverage, findings, metas }: { coverage: CoverageItem[]; findings: Finding[]; metas: DocumentMeta[] }) {
  const [showFound, setShowFound] = useState(false);
  const byId = new Map(findings.map((f) => [f.finding_id, f]));
  const source = new Map(metas.map((m) => [m.doc_id, m.source_name || m.title]));
  // One card per subject: two findings on one subject are one clash to a reader.
  const seen = new Set<string>();
  const unique = coverage.filter((c) => {
    const key = `${c.verdict}|${c.subject}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const confirmed = unique.filter((c) => c.verdict === "confirmed");
  const missed = confirmed.filter((c) => !c.mentioned);
  const found = confirmed.filter((c) => c.mentioned);
  const explained = unique.filter((c) => c.verdict !== "confirmed" && c.mentioned);

  return (
    <section className="rounded-2xl border border-rule bg-paper p-5 sm:p-6" aria-label="What the answer left out">
      <h3 className="text-[16px] font-bold">Did it find every contradiction?</h3>
      <p className="mt-1 text-[14px] text-pencil">
        Compared with the {confirmed.length} contradiction{confirmed.length === 1 ? "" : "s"} ClashMap verified in these
        sources, matched by subject words and figures. The matching line is shown, so you can judge each match.
      </p>
      <div className="mt-4 grid grid-cols-2 gap-3 xl:grid-cols-3">
        <Stat value={found.length} of={confirmed.length} label="Mentioned in the answer" tone="border-agree/30" />
        <Stat value={missed.length} of={confirmed.length} label="Missing from the answer" tone={missed.length ? "border-clash/40" : "border-rule"} />
        <Stat value={explained.length} label="Mentioned, but ClashMap explained it" tone={explained.length ? "border-steel/40" : "border-rule"} />
      </div>

      {missed.length > 0 && (
        <>
          <p className="mt-5 text-[13px] font-bold uppercase tracking-[0.06em] text-clash">Missing from the answer</p>
          <ul className="mt-2 space-y-3">
            {missed.map((c) => {
              const f = byId.get(c.finding_id);
              return (
                <li key={c.finding_id} className="rounded-xl border border-clash/30 bg-[color-mix(in_srgb,var(--color-clash)_4%,var(--color-paper))] px-4 py-3">
                  <p className="text-[15px] font-semibold first-letter:uppercase">
                    {c.subject}
                    {f?.contradiction_type && <span className="ml-2 text-[12px] font-bold text-clash">{f.contradiction_type}</span>}
                  </p>
                  {f && (
                    <ul className="mt-2 space-y-1.5">
                      {f.evidence.slice(0, 3).map((e) => (
                        <li key={e.claim_id} className="text-[14px] leading-relaxed">
                          <span className="font-semibold">{source.get(e.doc_id) ?? e.doc_id}:</span> “{e.quote.replace(/\s+/g, " ")}”
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {explained.length > 0 && (
        <>
          <p className="mt-5 text-[13px] font-bold uppercase tracking-[0.06em] text-steel">
            Mentioned, but not a real contradiction according to ClashMap
          </p>
          <ul className="mt-2 space-y-3">
            {explained.map((c) => {
              const f = byId.get(c.finding_id);
              return (
                <li key={c.finding_id} className="rounded-xl border border-steel/30 bg-[color-mix(in_srgb,var(--color-steel)_5%,var(--color-paper))] px-4 py-3">
                  <p className="text-[15px] font-semibold first-letter:uppercase">
                    {c.subject}
                    <span className="ml-2 text-[12px] font-bold text-steel">
                      {c.verdict === "rejected" ? "FALSE ALARM" : f?.contradiction_type ?? "EXPLAINED"}
                    </span>
                  </p>
                  <p className="mt-1 text-[13px] text-pencil">The answer says: {c.line}</p>
                  {f?.verifier_reason && <p className="mt-1.5 text-[14px] leading-relaxed">Why it is not a clash: {f.verifier_reason}</p>}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {found.length > 0 && (
        <div className="mt-4">
          <button
            type="button"
            onClick={() => setShowFound((v) => !v)}
            className="text-[14px] font-semibold text-ink underline decoration-ink/25 underline-offset-4 hover:decoration-ink"
          >
            {showFound ? "Hide" : "Show"} the {found.length} it mentions
          </button>
          {showFound && (
            <ul className="mt-2 space-y-2">
              {found.map((c) => (
                <li key={c.finding_id} className="rounded-lg border border-rule px-3 py-2 text-[14px]">
                  <span className="font-semibold first-letter:uppercase">{c.subject}</span>
                  <span className="block text-[13px] text-pencil">{c.line}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

function Stat({ value, of, label, tone }: { value: number; of?: number; label: string; tone: string }) {
  return (
    <div className={cx("rounded-2xl border p-4", tone)}>
      <p className="text-[28px] font-extrabold tabular-nums leading-none">
        {value}
        {of !== undefined && <span className="ml-1 text-[14px] font-semibold text-pencil">/ {of}</span>}
      </p>
      <p className="mt-2 text-[13px] font-bold">{label}</p>
    </div>
  );
}
