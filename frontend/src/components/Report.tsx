import { motion } from "motion/react";
import type { Finding, Takeaway } from "../types";
import { capital, EASE } from "./ui";
import { useOpenFinding } from "./workspace";

/** The reporter's brief: summary prose, then ranked takeaways with hanging numerals. */
export function Summary({
  summary,
  takeaways,
  findings,
}: {
  summary: string;
  takeaways: Takeaway[];
  findings: Map<string, Finding>;
}) {
  const open = useOpenFinding();
  return (
    <div className="grid gap-x-12 gap-y-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <motion.p
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: 0.6 }}
        className="max-w-[68ch] text-[17px] leading-[1.7] text-ink/85"
      >
        {summary}
      </motion.p>
      {takeaways.length > 0 && (
        <ol className="space-y-4">
          {takeaways.map((t, i) => (
            <motion.li
              key={t.takeaway_id}
              initial={{ opacity: 0, x: 12 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.45, ease: EASE, delay: 0.1 + i * 0.08 }}
              className="grid grid-cols-[2.25rem_minmax(0,1fr)] gap-2"
            >
              <span className="text-[28px] font-extrabold leading-none tracking-[-0.03em] text-ink tabular-nums">{t.rank}</span>
              <div className="text-[15px] leading-relaxed text-ink/85">
                {t.text}
                {t.finding_ids.length > 0 && (
                  <span className="mt-1 flex flex-wrap gap-x-3">
                    {t.finding_ids.map((id) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => open(id)}
                        className="text-[13px] font-semibold text-ink underline decoration-mark decoration-[3px] underline-offset-4 hover:bg-mark/40"
                      >
                        Evidence: {capital(findings.get(id)?.subject ?? "finding")}
                      </button>
                    ))}
                  </span>
                )}
              </div>
            </motion.li>
          ))}
        </ol>
      )}
    </div>
  );
}
