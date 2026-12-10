import { useMemo } from "react";
import { FindingCard } from "../components/FindingCard";
import { FindingList, RejectedList, TraceTable } from "../components/Lists";
import { Matrix } from "../components/Matrix";
import { Pipeline } from "../components/Pipeline";
import { HeadlineStats, Summary } from "../components/Report";
import { Badge, Card, Section, Spinner } from "../components/ui";
import { navigate, useAnalysis } from "../hooks";
import { bucketFindings, isTerminal, sourceName, TYPE_HELP, verifierHeadline } from "../logic";
import type { AnalysisResult } from "../types";

function Header({ result }: { result: AnalysisResult }) {
  const running = !isTerminal(result.status);
  return (
    <div className="space-y-3">
      <button type="button" onClick={() => navigate("/")} className="text-sm text-indigo-600 hover:underline">
        ← New analysis
      </button>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">
          {result.topic ? `Sample: ${result.topic.replace(/_/g, " ")}` : "Uploaded documents"}
        </h1>
        {running && (
          <Badge tone="wait">
            <Spinner className="h-3 w-3" /> {result.status === "PENDING" ? "Starting" : "Running"}
          </Badge>
        )}
        {result.status === "FAILED" && <Badge tone="danger">Failed</Badge>}
        {result.mode === "replay" && (
          <Badge tone="warn" title="A real, recorded pipeline run, re-played with compressed timing">
            Replay of recorded run {result.replay_of}
          </Badge>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {result.documents.map((d) => (
          <span key={d.doc_id} className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm">
            <span className="font-medium">{sourceName(d)}</span>
            <span className="ml-2 text-slate-500">{d.published ?? "undated"}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

function Placeholder({ children }: { children: string }) {
  return <p className="rounded-xl border border-dashed border-slate-300 px-5 py-6 text-center text-sm text-slate-500">{children}</p>;
}

export function AnalysisPage({ id }: { id: string }) {
  const { result, documents, error } = useAnalysis(id);

  const claims = useMemo(() => new Map((result?.claims ?? []).map((c) => [c.claim_id, c])), [result?.claims]);
  const findingsById = useMemo(() => new Map((result?.findings ?? []).map((f) => [f.finding_id, f])), [result?.findings]);

  if (!result) {
    return error ? (
      <Card className="p-6">
        <p className="font-medium text-rose-700">{error}</p>
        <button type="button" onClick={() => navigate("/")} className="mt-3 text-sm text-indigo-600 hover:underline">
          ← Back
        </button>
      </Card>
    ) : (
      <div className="flex items-center gap-2 text-slate-500"><Spinner /> Loading…</div>
    );
  }

  const buckets = bucketFindings(result.findings);
  const headline = verifierHeadline(result);
  const judged = result.trace.some((s) => s.agent === "judge" && s.status === "OK");
  const metas = result.documents;
  const cardProps = { verifierRan: headline.ran, claims, metas, documents };

  return (
    <div className="space-y-8">
      <Header result={result} />

      <Pipeline trace={result.trace} status={result.status} />

      {error && <p className="text-sm text-amber-700">Connection issue, retrying: {error}</p>}
      {result.status === "FAILED" && (
        <Card className="border-rose-200 bg-rose-50 p-5">
          <p className="font-medium text-rose-800">The analysis did not finish.</p>
          <p className="mt-1 text-sm text-rose-700">{result.error}</p>
          {result.topic && (
            <p className="mt-2 text-sm text-rose-700">A recorded run of this sample can be replayed from the start page.</p>
          )}
        </Card>
      )}
      {result.warnings.length > 0 && (
        <Card className="border-amber-200 bg-amber-50 p-4">
          <ul className="list-disc space-y-1 pl-5 text-sm text-amber-900">
            {result.warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
        </Card>
      )}

      {(judged || result.findings.length > 0) && (
        <HeadlineStats
          headline={headline}
          counts={{
            contradictions: buckets.contradictions.length,
            explained: buckets.explained.length,
            consensus: buckets.consensus.length,
            unique: buckets.unique.length,
          }}
        />
      )}

      {result.executive_summary ? (
        <Summary summary={result.executive_summary} takeaways={result.takeaways} findings={findingsById} />
      ) : (
        !isTerminal(result.status) && <Placeholder>The summary is written last, from verified findings only.</Placeholder>
      )}

      <Section
        id="contradictions"
        title="Contradictions"
        count={buckets.contradictions.length}
        hint="Where the sources genuinely disagree, with each source's own words side by side."
      >
        {buckets.contradictions.length ? (
          <div className="space-y-4">
            {buckets.contradictions.map((f) => <FindingCard key={f.finding_id} finding={f} {...cardProps} />)}
          </div>
        ) : (
          <Placeholder>
            {judged ? "No genuine contradictions between these sources." : "Candidate contradictions appear here once the judge has ruled."}
          </Placeholder>
        )}
      </Section>

      {buckets.explained.length > 0 && (
        <Section
          id="explained"
          title="Explained differences"
          count={buckets.explained.length}
          hint="Looked like contradictions; the verifier found timing or stated conditions explain them."
        >
          <div className="space-y-4">
            {buckets.explained.map((f) => <FindingCard key={f.finding_id} finding={f} {...cardProps} />)}
          </div>
        </Section>
      )}

      {buckets.rejected.length > 0 && <RejectedList findings={buckets.rejected} />}

      {result.matrix.length > 0 && (
        <Section title="Source matrix" hint="Who says what on each subject. Click a row for its evidence.">
          <Matrix rows={result.matrix} metas={metas} claims={claims} />
        </Section>
      )}

      {buckets.consensus.length > 0 && (
        <Section id="consensus" title="Where the sources agree" count={buckets.consensus.length}>
          <FindingList findings={buckets.consensus} claims={claims} metas={metas} documents={documents} />
        </Section>
      )}

      {buckets.unique.length > 0 && (
        <Section id="unique" title="Single-source insights" count={buckets.unique.length} hint="Raised by only one source.">
          <FindingList findings={buckets.unique} claims={claims} metas={metas} documents={documents} />
        </Section>
      )}

      {result.trace.length > 0 && <TraceTable trace={result.trace} />}

      <footer className="border-t border-slate-200 pt-4 text-xs text-slate-500">
        <p className="font-medium text-slate-600">Contradiction types</p>
        <ul className="mt-1 grid gap-1 sm:grid-cols-2">
          {Object.entries(TYPE_HELP).map(([type, help]) => (
            <li key={type}><span className="font-medium text-slate-700">{type}</span> — {help}</li>
          ))}
        </ul>
      </footer>
    </div>
  );
}
