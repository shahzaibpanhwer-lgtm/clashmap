import { LayoutGroup, motion } from "motion/react";
import { useMemo } from "react";
import { ClashMapPanel } from "../components/ClashMap";
import { FindingCard } from "../components/FindingCard";
import { FindingList, RejectedList, TraceTable } from "../components/Lists";
import { Matrix } from "../components/Matrix";
import { Pipeline } from "../components/Pipeline";
import { Summary } from "../components/Report";
import { button, EASE, Section, Spinner } from "../components/ui";
import { navigate, useAnalysis } from "../hooks";
import { bucketFindings, headlineFor, isTerminal, TYPE_HELP, verifierHeadline } from "../logic";
import type { AnalysisResult } from "../types";

const pretty = (topic: string) => topic.replace(/_/g, " ");

function Status({ result }: { result: AnalysisResult }) {
  const running = !isTerminal(result.status);
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px]">
      {running && (
        <span className="inline-flex items-center gap-2 font-bold">
          <Spinner className="h-3.5 w-3.5" /> {result.status === "PENDING" ? "Starting" : "Running"}
        </span>
      )}
      {result.status === "COMPLETE" && <span className="font-bold">Complete</span>}
      {result.status === "FAILED" && <span className="font-bold text-clash">Failed</span>}
      <span className="text-pencil">{result.topic ? `Sample set: ${pretty(result.topic)}` : "Your documents"}</span>
      {result.mode === "replay" && (
        <span
          className="rounded-md border border-ink/70 px-2 py-0.5 font-semibold"
          title="A real, recorded pipeline run, replayed with compressed timing. Results are exactly as recorded."
        >
          Replay of recorded run {result.replay_of}, timing compressed
        </span>
      )}
    </div>
  );
}

export function AnalysisPage({ id }: { id: string }) {
  const { result, documents, error } = useAnalysis(id);
  const claims = useMemo(() => new Map((result?.claims ?? []).map((c) => [c.claim_id, c])), [result?.claims]);
  const findingsById = useMemo(() => new Map((result?.findings ?? []).map((f) => [f.finding_id, f])), [result?.findings]);

  if (!result) {
    return error ? (
      <div className="py-16">
        <p className="text-[24px] font-bold">{error}</p>
        <button type="button" onClick={() => navigate("/")} className={`${button.secondary} mt-6`}>
          Back to the start
        </button>
      </div>
    ) : (
      <div className="flex items-center gap-3 py-16 text-pencil">
        <Spinner /> Loading the analysis
      </div>
    );
  }

  const buckets = bucketFindings(result.findings);
  const verifier = verifierHeadline(result);
  const judged = result.trace.some((s) => s.agent === "judge" && s.status === "OK");
  const headline = headlineFor(result);
  const metas = result.documents;
  const cardProps = { verifierRan: verifier.ran, claims, metas, documents };

  return (
    <div className="space-y-14">
      <header className="space-y-4">
        <Status result={result} />
        <motion.div
          key={headline.title}
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.45, ease: EASE }}
        >
            <h1 className="max-w-[22ch] text-[clamp(32px,4.6vw,52px)] font-extrabold leading-[1.05] tracking-[-0.03em]">
              {headline.title}
            </h1>
            <p className="mt-3 max-w-[62ch] text-[17px] leading-relaxed text-pencil">{headline.sub}</p>
        </motion.div>
      </header>

      <Pipeline trace={result.trace} status={result.status} />

      {error && <p className="text-[14px] text-clash">Connection trouble, retrying: {error}</p>}
      {result.status === "FAILED" && result.topic && (
        <p className="text-[15px]">
          A recorded run of this sample can be replayed from the{" "}
          <button type="button" className={button.quiet} onClick={() => navigate("/")}>start page</button>.
        </p>
      )}
      {result.warnings.length > 0 && (
        <ul className="space-y-1 rounded-2xl bg-mark/30 px-5 py-4 text-[14px]">
          {result.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}

      <ClashMapPanel
        metas={metas}
        findings={result.findings}
        claims={claims}
        buckets={buckets}
        verifierRan={verifier.ran}
        judged={judged}
      />

      {result.executive_summary ? (
        <Section title="The brief" hint="Written last, from verified findings only.">
          <Summary summary={result.executive_summary} takeaways={result.takeaways} findings={findingsById} />
        </Section>
      ) : null}

      <LayoutGroup>
        <Section
          id="contradictions"
          title={verifier.ran ? "Genuine contradictions" : "Contradictions"}
          count={buckets.contradictions.length}
          hint="Each source's own words, side by side, with the passage highlighted."
        >
          {buckets.contradictions.length ? (
            <div>
              {buckets.contradictions.map((f) => <FindingCard key={f.finding_id} finding={f} {...cardProps} />)}
            </div>
          ) : (
            <p className="text-[15px] text-pencil">
              {judged ? "No genuine contradictions between these sources." : "Candidates appear here as soon as the judge has ruled."}
            </p>
          )}
        </Section>

        {buckets.explained.length > 0 && (
          <Section
            id="explained"
            title="Explained differences"
            count={buckets.explained.length}
            hint="They looked like contradictions until the verifier checked timing and stated conditions."
          >
            <div>
              {buckets.explained.map((f) => <FindingCard key={f.finding_id} finding={f} {...cardProps} />)}
            </div>
          </Section>
        )}

        {buckets.rejected.length > 0 && (
          <Section id="rejected" title="Rejected false alarms" count={buckets.rejected.length} hint="Flagged by the judge, thrown out by the verifier.">
            <RejectedList findings={buckets.rejected} metas={metas} />
          </Section>
        )}
      </LayoutGroup>

      {result.matrix.length > 0 && (
        <Section title="Who says what" hint="Every subject against every source. Click a row for its evidence.">
          <Matrix rows={result.matrix} metas={metas} claims={claims} />
        </Section>
      )}

      {buckets.consensus.length > 0 && (
        <Section id="consensus" title="Where the sources agree" count={buckets.consensus.length}>
          <FindingList findings={buckets.consensus} claims={claims} metas={metas} documents={documents} />
        </Section>
      )}

      {buckets.unique.length > 0 && (
        <Section id="unique" title="Raised by one source only" count={buckets.unique.length}>
          <FindingList findings={buckets.unique} claims={claims} metas={metas} documents={documents} />
        </Section>
      )}

      {result.trace.length > 0 && (
        <div className="border-t border-ink pt-5">
          <TraceTable trace={result.trace} />
        </div>
      )}

      <footer className="grid gap-x-8 gap-y-3 border-t border-rule pt-6 text-[13px] sm:grid-cols-2 lg:grid-cols-4">
        {Object.entries(TYPE_HELP).map(([type, help]) => (
          <p key={type}>
            <span className="font-bold">{type.charAt(0) + type.slice(1).toLowerCase()}.</span>{" "}
            <span className="text-pencil">{help}.</span>
          </p>
        ))}
      </footer>
    </div>
  );
}
