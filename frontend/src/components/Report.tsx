import type { VerifierHeadline } from "../logic";
import type { Finding, Takeaway } from "../types";
import { Card, findingAnchor, jumpTo } from "./ui";

/** The verifier's effect, as the headline: how many of the judge's calls it overruled. */
export function HeadlineStats({
  headline,
  counts,
}: {
  headline: VerifierHeadline;
  counts: { contradictions: number; explained: number; consensus: number; unique: number };
}) {
  const tiles = [
    { label: "Genuine contradictions", value: counts.contradictions, tone: "text-rose-700", target: "contradictions" },
    { label: "Explained differences", value: counts.explained, tone: "text-sky-700", target: "explained" },
    { label: "Points of agreement", value: counts.consensus, tone: "text-emerald-700", target: "consensus" },
    { label: "Single-source insights", value: counts.unique, tone: "text-slate-700", target: "unique" },
  ];
  return (
    <div className="grid gap-3 lg:grid-cols-[1.4fr_repeat(4,1fr)]">
      <Card className="border-indigo-200 bg-indigo-50/50 p-4">
        <p className="text-xs font-medium uppercase tracking-wide text-indigo-700">Verifier</p>
        {headline.ran ? (
          <>
            <p className="mt-1 text-2xl font-semibold tabular-nums">
              {headline.overruled} of {headline.candidates}
            </p>
            <p className="text-sm text-slate-600">
              candidate contradictions overruled
              {headline.overruled > 0 && (
                <span className="text-slate-500">
                  {" "}({headline.downgraded} explained by timing or conditions, {headline.rejected} rejected
                  {headline.deterministic > 0 && `, ${headline.deterministic} by unit-normalized figures`})
                </span>
              )}
            </p>
          </>
        ) : (
          <p className="mt-1 text-sm text-slate-500">
            {headline.candidates ? `${headline.candidates} candidates awaiting verification…` : "Waiting for the judge…"}
          </p>
        )}
      </Card>
      {tiles.map((t) => (
        <button
          key={t.label}
          type="button"
          onClick={() => jumpTo(t.target)}
          className="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-slate-300"
        >
          <p className={`text-2xl font-semibold tabular-nums ${t.tone}`}>{t.value}</p>
          <p className="text-sm text-slate-600">{t.label}</p>
        </button>
      ))}
    </div>
  );
}

export function Summary({
  summary,
  takeaways,
  findings,
}: {
  summary: string;
  takeaways: Takeaway[];
  findings: Map<string, Finding>;
}) {
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold tracking-tight">Executive summary</h2>
      <p className="mt-2 leading-relaxed text-slate-700">{summary}</p>
      {takeaways.length > 0 && (
        <>
          <h3 className="mt-5 text-sm font-semibold uppercase tracking-wide text-slate-500">Takeaways</h3>
          <ol className="mt-2 space-y-2">
            {takeaways.map((t) => (
              <li key={t.takeaway_id} className="flex gap-3">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-900 text-[11px] font-semibold text-white">
                  {t.rank}
                </span>
                <div className="text-sm leading-relaxed text-slate-700">
                  {t.text}{" "}
                  {t.finding_ids.map((id) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => jumpTo(findingAnchor(id))}
                      className="ml-1 rounded bg-slate-100 px-1.5 text-[11px] text-slate-600 hover:bg-indigo-100 hover:text-indigo-700"
                      title={findings.get(id)?.subject}
                    >
                      evidence ↗
                    </button>
                  ))}
                </div>
              </li>
            ))}
          </ol>
        </>
      )}
    </Card>
  );
}
