import type {
  AgentName,
  AnalysisResult,
  AnalysisStatus,
  Claim,
  DocumentMeta,
  Finding,
  IngestedDocument,
  MatrixVerdict,
  Paragraph,
  TraceStep,
} from "./types";

export const STAGES: AgentName[] = ["ingest", "extractor", "aligner", "judge", "verifier", "reporter"];

export const STAGE_LABEL: Record<AgentName, string> = {
  ingest: "Ingest",
  extractor: "Extractor",
  aligner: "Aligner",
  judge: "Judge",
  verifier: "Verifier",
  reporter: "Reporter",
};

export const STAGE_ROLE: Record<AgentName, string> = {
  ingest: "Parse files into addressable paragraphs",
  extractor: "Pull atomic claims with verbatim quotes",
  aligner: "Group claims about the same subject",
  judge: "Flag agreements and candidate contradictions",
  verifier: "Re-check every candidate; overrule false alarms",
  reporter: "Summary and takeaways from verified findings",
};

export function isTerminal(status: AnalysisStatus): boolean {
  return status === "COMPLETE" || status === "FAILED";
}

/** Same rule as the backend reporter's `verdict_of`. */
export function verdictOf(f: Finding): MatrixVerdict {
  if (f.kind === "UNIQUE") return "unique";
  if (f.kind === "CONSENSUS") return "consensus";
  if (f.verifier_status === "REJECTED") return "rejected";
  if (f.verifier_status === "DOWNGRADED") return "explained";
  return "contradiction";
}

export interface FindingBuckets {
  contradictions: Finding[];
  explained: Finding[];
  rejected: Finding[];
  consensus: Finding[];
  unique: Finding[];
}

export function bucketFindings(findings: Finding[]): FindingBuckets {
  const buckets: FindingBuckets = {
    contradictions: [],
    explained: [],
    rejected: [],
    consensus: [],
    unique: [],
  };
  const key: Record<MatrixVerdict, keyof FindingBuckets> = {
    contradiction: "contradictions",
    explained: "explained",
    rejected: "rejected",
    consensus: "consensus",
    unique: "unique",
  };
  for (const f of findings) buckets[key[verdictOf(f)]].push(f);
  const byConfidence = (a: Finding, b: Finding) => b.confidence - a.confidence;
  buckets.contradictions.sort(byConfidence);
  buckets.explained.sort(byConfidence);
  return buckets;
}

export interface VerifierHeadline {
  /** The verifier has run (its trace step finished). */
  ran: boolean;
  candidates: number;
  confirmed: number;
  downgraded: number;
  rejected: number;
  unverified: number;
  /** downgraded + rejected: the judge's calls the verifier did not let stand. */
  overruled: number;
  /** Rejections settled in Python from normalized figures, without a model. */
  deterministic: number;
}

export function verifierHeadline(result: AnalysisResult): VerifierHeadline {
  const step = result.trace.find((s) => s.agent === "verifier");
  const candidates = result.findings.filter((f) => f.kind === "CONTRADICTION");
  const count = (status: Finding["verifier_status"]) =>
    candidates.filter((f) => f.verifier_status === status).length;
  const downgraded = count("DOWNGRADED");
  const rejected = count("REJECTED");
  return {
    ran: step?.status === "OK",
    candidates: candidates.length,
    confirmed: count("CONFIRMED"),
    downgraded,
    rejected,
    unverified: count("NOT_CHECKED"),
    overruled: downgraded + rejected,
    deterministic: Number(step?.detail.deterministic_rejections ?? 0),
  };
}

/** What the badge on a contradiction says about verification. */
export function verificationLabel(
  f: Finding,
  verifierRan: boolean,
): { text: string; tone: "ok" | "wait" | "warn" | "info" | "muted" } {
  switch (f.verifier_status) {
    case "CONFIRMED":
      return { text: "Confirmed by verifier", tone: "ok" };
    case "DOWNGRADED":
      return { text: "Explained by verifier", tone: "info" };
    case "REJECTED":
      return { text: "Rejected by verifier", tone: "muted" };
    default:
      return verifierRan
        ? { text: "Unverified", tone: "warn" }
        : { text: "Awaiting verification", tone: "wait" };
  }
}

// -- evidence ------------------------------------------------------------------

export interface Segment {
  text: string;
  mark: boolean;
}

const fold = (s: string) => s.replace(/[‘’]/g, "'").replace(/[“”]/g, '"').toLowerCase();

/**
 * Split a paragraph into plain and highlighted segments for one quote.
 *
 * Prefers the grounded document offsets (exact, computed at ingest); falls
 * back to a case- and quote-mark-insensitive search; if the quote cannot be
 * found the paragraph is shown unmarked rather than guessing.
 */
export function highlightQuote(
  paragraph: Paragraph,
  quote: string,
  charStart?: number | null,
  charEnd?: number | null,
): { segments: Segment[]; found: boolean } {
  const text = paragraph.text;
  let start = -1;
  let end = -1;
  if (
    charStart != null &&
    charEnd != null &&
    charStart >= paragraph.char_start &&
    charEnd <= paragraph.char_end &&
    charEnd > charStart
  ) {
    start = charStart - paragraph.char_start;
    end = charEnd - paragraph.char_start;
  } else if (quote) {
    const at = fold(text).indexOf(fold(quote.trim()));
    if (at >= 0) {
      start = at;
      end = at + quote.trim().length;
    }
  }
  if (start < 0) return { segments: [{ text, mark: false }], found: false };
  const segments: Segment[] = [];
  if (start > 0) segments.push({ text: text.slice(0, start), mark: false });
  segments.push({ text: text.slice(start, end), mark: true });
  if (end < text.length) segments.push({ text: text.slice(end), mark: false });
  return { segments, found: true };
}

export interface EvidenceColumn {
  meta: DocumentMeta;
  items: { claim: Claim; paragraph: Paragraph | null; document: IngestedDocument | null }[];
}

/** One column per source, in document order, each with its cited claims. */
export function evidenceColumns(
  finding: Finding,
  claims: Map<string, Claim>,
  metas: DocumentMeta[],
  documents: Map<string, IngestedDocument>,
): EvidenceColumn[] {
  const columns: EvidenceColumn[] = [];
  for (const meta of metas) {
    const items = finding.claim_ids
      .map((id) => claims.get(id))
      .filter((c): c is Claim => !!c && c.doc_id === meta.doc_id)
      .map((claim) => {
        const document = documents.get(meta.doc_id) ?? null;
        const paragraph =
          document?.paragraphs.find((p) => p.paragraph_index === claim.paragraph_index) ?? null;
        return { claim, paragraph, document };
      });
    if (items.length) columns.push({ meta, items });
  }
  return columns;
}

// -- trace ---------------------------------------------------------------------

const n = (v: number | string | undefined) => Number(v ?? 0);

/** One plain line per agent, from its trace detail. */
export function stageSummary(step: TraceStep): string {
  const d = step.detail;
  switch (step.agent) {
    case "ingest":
      return step.message || "Documents parsed";
    case "extractor": {
      const failed = n(d.documents_failed);
      return `${step.outputs_count} claims` + (failed ? ` · ${failed} document(s) failed` : "");
    }
    case "aligner":
      return d.pairs_if_blind !== undefined
        ? `${n(d.pairs_if_blind)} possible pairs → ${n(d.pairs_considered)} compared → ${n(d.groups_confirmed)} groups`
        : step.message;
    case "judge":
      return `${n(d.contradiction_candidates)} candidate contradictions · ${n(d.consensus)} agreements · ${n(d.unique)} unique`;
    case "verifier":
      return d.candidates !== undefined
        ? `${n(d.confirmed)} confirmed · ${n(d.downgraded)} explained · ${n(d.rejected)} rejected` +
            (n(d.not_checked) ? ` · ${n(d.not_checked)} unverified` : "")
        : step.message;
    case "reporter":
      return step.message;
  }
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null) return "";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function sourceName(meta: DocumentMeta | undefined, fallback = "Unknown source"): string {
  return meta?.source_name || meta?.title || fallback;
}

export const TYPE_HELP: Record<string, string> = {
  DIRECT: "Opposite claims about the same thing",
  NUMERIC: "Different figures for the same quantity, after unit normalization",
  TEMPORAL: "A newer source updates an older view, or different periods",
  CONDITIONAL: "Each claim rests on a different stated condition or scenario",
};

// -- client-side upload checks (the server re-checks everything) ---------------

export const ACCEPTED_EXTENSIONS = [".pdf", ".md", ".markdown", ".txt", ".text", ".json"];

export function checkUploads(files: File[], maxDocuments = 4, maxMb = 10): string | null {
  if (files.length < 2) return "Choose at least 2 documents to compare.";
  if (files.length > maxDocuments) return `Choose at most ${maxDocuments} documents.`;
  for (const file of files) {
    const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (!ACCEPTED_EXTENSIONS.includes(ext))
      return `${file.name}: unsupported type. Use PDF, Markdown, text or JSON.`;
    if (file.size > maxMb * 1024 * 1024) return `${file.name} is larger than ${maxMb} MB.`;
    if (file.size === 0) return `${file.name} is empty.`;
  }
  return null;
}

// -- prose cleanup --------------------------------------------------------------

const CLAIM_ID_REF = /\s*\((?:[\w-]+_c\d+)(?:\s*(?:,|and)\s*[\w-]+_c\d+)*\)/g;

/** Model prose sometimes cites internal claim ids, e.g. "Aurum (gold_2027_a_c06)". Drop them for display. */
export function cleanProse(text: string | null | undefined): string {
  return (text ?? "").replace(CLAIM_ID_REF, "").replace(/\s{2,}/g, " ").trim();
}
