import { AnimatePresence, motion } from "motion/react";
import { useRef, useState, type FormEvent } from "react";
import { api } from "../api";
import { prettyDate } from "./ClashMap";
import { cleanProse } from "../logic";
import type { Answer, DocumentMeta, Finding } from "../types";
import { cx, EASE, Spinner } from "./ui";

interface Turn {
  question: string;
  answer?: Answer;
  error?: string;
}

/** A few questions worth asking, drawn from what the analysis found. */
export function suggestedQuestions(findings: Finding[]): string[] {
  const contested = findings
    .filter((f) => f.kind === "CONTRADICTION" && f.verifier_status !== "REJECTED")
    .slice(0, 2)
    .map((f) => `What do the sources say about ${f.subject.toLowerCase()}, and why do they differ?`);
  return [...contested, "Where do all the sources agree?"].slice(0, 3);
}

/**
 * Ask the sources: a question answered from the documents alone. Every
 * statement comes with a quote that was checked, in code, to appear word for
 * word in the paragraph it cites.
 */
export function AskPanel({ id, findings, metas }: { id: string; findings: Finding[]; metas: DocumentMeta[] }) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const paragraphs = metas.reduce((n, m) => n + m.paragraph_count, 0);

  async function ask(text: string) {
    const q = text.trim();
    if (q.length < 3 || busy) return;
    setBusy(true);
    setQuestion("");
    setTurns((t) => [{ question: q }, ...t]);
    try {
      const answer = await api.ask(id, q);
      setTurns((t) => [{ question: q, answer }, ...t.slice(1)]);
    } catch (err) {
      setTurns((t) => [{ question: q, error: (err as Error).message }, ...t.slice(1)]);
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void ask(question);
  }

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-rule bg-paper p-5 sm:p-6">
        <h2 className="text-[18px] font-bold tracking-[-0.01em]">Ask the sources</h2>
        <p className="mt-1 max-w-[70ch] text-[14px] text-pencil">
          Answers come only from these {metas.length} documents. Every statement carries a quote, and each quote is
          checked word for word against its paragraph before you see it.
        </p>
        <form onSubmit={submit} className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="sr-only" htmlFor="ask-input">Your question</label>
          <textarea
            id="ask-input"
            ref={input}
            rows={2}
            value={question}
            maxLength={500}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void ask(question);
              }
            }}
            placeholder="e.g. Which source is most bullish on gold, and what is it assuming?"
            className="min-h-[52px] flex-1 resize-y rounded-xl border border-rule bg-paper px-4 py-3 text-[15px] leading-snug outline-none transition placeholder:text-faint focus:border-brand focus:ring-2 focus:ring-brand/20"
          />
          <button
            type="submit"
            disabled={busy || question.trim().length < 3}
            className="inline-flex h-[52px] items-center justify-center gap-2 rounded-xl bg-brand px-5 text-[15px] font-semibold text-paper transition hover:bg-brand/85 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy ? <Spinner /> : "Ask"}
          </button>
        </form>
        {turns.length === 0 && (
          <div className="mt-4 flex flex-wrap gap-2">
            {suggestedQuestions(findings).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => void ask(s)}
                className="rounded-full border border-rule bg-wash px-3.5 py-1.5 text-left text-[13px] text-ink/80 transition hover:border-brand hover:text-brand"
              >
                {s}
              </button>
            ))}
          </div>
        )}
      </section>

      <AnimatePresence initial={false}>
        {turns.map((turn, i) => (
          <motion.section
            key={`${turns.length - i}`}
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, ease: EASE }}
            className="rounded-2xl border border-rule bg-paper p-5 sm:p-6"
          >
            <p className="text-[13px] font-bold uppercase tracking-[0.08em] text-faint">Question</p>
            <p className="mt-1 text-[17px] font-bold leading-snug">{turn.question}</p>

            {!turn.answer && !turn.error && (
              <p className="mt-4 flex items-center gap-3 text-[14px] text-pencil">
                <Spinner /> Searching {paragraphs} paragraphs with Gemini embeddings, then answering from the closest…
              </p>
            )}
            {turn.error && <p className="mt-4 text-[14px] text-clash">{turn.error}</p>}
            {turn.answer && <AnswerView answer={turn.answer} metas={metas} />}
          </motion.section>
        ))}
      </AnimatePresence>
    </div>
  );
}

function AnswerView({ answer, metas }: { answer: Answer; metas: DocumentMeta[] }) {
  return (
    <div className="mt-4">
      <div className="flex flex-wrap gap-2">
        {answer.sources_disagree && (
          <span className="rounded-full bg-clash/10 px-2.5 py-0.5 text-[12px] font-bold text-clash">Sources disagree</span>
        )}
        {!answer.answerable && (
          <span className="rounded-full bg-mark/40 px-2.5 py-0.5 text-[12px] font-bold text-ink">Not answered by these sources</span>
        )}
        {answer.citations.length > 0 && (
          <span className="rounded-full bg-agree/10 px-2.5 py-0.5 text-[12px] font-bold text-agree">
            {answer.citations.length} quote{answer.citations.length > 1 ? "s" : ""} checked against the sources
          </span>
        )}
      </div>
      <p className="mt-3 max-w-[75ch] text-[16px] leading-relaxed">{cleanProse(answer.answer, metas)}</p>

      {answer.citations.length > 0 && (
        <ul className="mt-4 grid gap-3 md:grid-cols-2">
          {answer.citations.map((c, i) => (
            <li key={i} className="rounded-xl border border-rule bg-wash px-4 py-3">
              <p className="flex items-baseline justify-between gap-3 text-[13px]">
                <span className="font-bold">{c.source}</span>
                <span className="shrink-0 text-pencil">
                  {c.published ? `${prettyDate(c.published)} · ` : ""}¶ {c.paragraph_index + 1}
                </span>
              </p>
              <p className="mt-1.5 text-[14px] leading-relaxed">
                <mark className="rounded-sm bg-mark px-0.5 text-ink">“{c.quote}”</mark>
              </p>
            </li>
          ))}
        </ul>
      )}

      <p className={cx("mt-4 text-[12px] text-pencil")}>
        Searched the {answer.paragraphs_searched} closest paragraphs · {answer.model}
        {answer.corrected && " · a quote did not check out, so the model was asked again"}
        {answer.dropped_citations > 0 &&
          ` · ${answer.dropped_citations} quote${answer.dropped_citations > 1 ? "s" : ""} not found in the sources, left out`}
      </p>
    </div>
  );
}
