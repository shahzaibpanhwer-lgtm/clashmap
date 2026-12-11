import type {
  AgentName,
  AnalysisResult,
  AnalysisStatus,
  Claim,
  DocumentMeta,
  EvidenceRef,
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

/** Files picked or dropped in several goes: one list, a name chosen again replaces the earlier file. */
export function mergeUploads(existing: File[], added: File[]): File[] {
  const byName = new Map(existing.map((f) => [f.name, f]));
  for (const f of added) byName.set(f.name, f);
  return [...byName.values()];
}

/** The short badge shown beside a file: PDF, MD, TXT or JSON. */
export function fileKind(name: string): string {
  const ext = name.slice(name.lastIndexOf(".") + 1).toLowerCase();
  if (ext === "markdown") return "MD";
  if (ext === "text") return "TXT";
  return ext.toUpperCase().slice(0, 4);
}

// -- prose cleanup --------------------------------------------------------------

// claim ids (gold_2027_a_c06) or document ids (gold_2027_a): snake_case tokens with two or more underscores
const ID = "[a-z0-9-]+(?:_[a-z0-9-]+){2,}";
const CLAIM_ID_REF = new RegExp(`\\s*\\(${ID}(?:\\s*(?:,|and)\\s*${ID})*\\)`, "gi");

/** Model prose sometimes cites internal claim ids, e.g. "Aurum (gold_2027_a_c06)". Drop them for display. */
export function cleanProse(text: string | null | undefined, metas: DocumentMeta[] = []): string {
  let out = (text ?? "").replace(CLAIM_ID_REF, "");
  // A bare document id used as a name ("Ev_2027_northline states ..."): show the
  // source instead. Only ids with an underscore, so an id like "report" can
  // never replace an ordinary word.
  for (const meta of metas) {
    if (!meta.doc_id.includes("_")) continue;
    const id = meta.doc_id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    out = out.replace(new RegExp(`(?<![\\w-])${id}(?![\\w-])`, "gi"), sourceName(meta, meta.doc_id));
  }
  return out.replace(/\s{2,}/g, " ").trim();
}

// -- a claim's figure, for display ---------------------------------------------

/**
 * The figure a claim states, as a chip. Normally the Python-normalised value
 * ("1,180 tonne" for "1.18kt"), which is what the comparison used. Prices per
 * weight are normalised to US dollars per troy ounce (the gold corpus); for a
 * source that didn't quote ounces ("$14,000 per tonne" of lithium) that reads
 * as nonsense, so show the source's own figure instead.
 */
export function figureLabel(claim: Claim): string | null {
  if (claim.norm_value == null || !claim.norm_unit) return null;
  if (claim.norm_unit === "usd_per_oz" && !/\b(oz|ounces?)\b|\/oz/i.test(claim.quote)) {
    return claim.value != null && claim.unit ? `${claim.value.toLocaleString()} ${claim.unit.replace(/_/g, " ")}` : null;
  }
  return `${claim.norm_value.toLocaleString()} ${claim.norm_unit.replace(/_/g, " ")}`;
}

// -- verifier state per finding --------------------------------------------------

export type RulingState = "confirmed" | "explained" | "rejected" | "checking" | "unverified";

/** The verifier's ruling on a contradiction candidate, as one display state. */
export function rulingState(f: Finding, verifierRan: boolean): RulingState {
  switch (f.verifier_status) {
    case "CONFIRMED":
      return "confirmed";
    case "DOWNGRADED":
      return "explained";
    case "REJECTED":
      return "rejected";
    default:
      return verifierRan ? "unverified" : "checking";
  }
}

// -- the clash map: sources on a time axis, findings as arcs ---------------------

export type ArcState = "clash" | "checking" | "explained" | "rejected" | "agree";

export interface MapNode {
  meta: DocumentMeta;
  /** Single-source insights raised by this document. */
  unique: number;
}

export interface MapArc {
  key: string;
  findingId: string;
  subject: string;
  from: number;
  to: number;
  side: "above" | "below";
  state: ArcState;
  /** Nesting depth among arcs joining the same two sources on the same side. */
  level: number;
}

const ARC_ORDER: Record<ArcState, number> = { clash: 0, checking: 1, explained: 2, rejected: 3, agree: 0 };

function arcState(f: Finding): ArcState {
  if (f.kind === "CONSENSUS") return "agree";
  if (f.verifier_status === "REJECTED") return "rejected";
  if (f.verifier_status === "DOWNGRADED") return "explained";
  if (f.verifier_status === "CONFIRMED") return "clash";
  return "checking";
}

/**
 * Sources ordered oldest to newest; each contradiction an arc above the axis
 * between the sources it involves, each agreement an arc below. A finding
 * across three sources joins neighbours, so no arc passes under a label.
 */
export function clashMapLayout(
  metas: DocumentMeta[],
  findings: Finding[],
  claims: Map<string, Claim>,
): { nodes: MapNode[]; arcs: MapArc[] } {
  const ordered = metas
    .map((meta, i) => ({ meta, i }))
    .sort((a, b) => {
      const pa = a.meta.published ?? "￿";
      const pb = b.meta.published ?? "￿";
      return pa === pb ? a.i - b.i : pa < pb ? -1 : 1;
    })
    .map(({ meta }) => meta);
  const position = new Map(ordered.map((m, i) => [m.doc_id, i]));
  const unique = new Map<string, number>();
  const raw: Omit<MapArc, "level">[] = [];

  for (const f of findings) {
    const docs = [...new Set(f.claim_ids.map((id) => claims.get(id)?.doc_id))]
      .filter((d): d is string => !!d && position.has(d))
      .map((d) => position.get(d)!)
      .sort((a, b) => a - b);
    if (f.kind === "UNIQUE") {
      const doc = ordered[docs[0]]?.doc_id;
      if (doc) unique.set(doc, (unique.get(doc) ?? 0) + 1);
      continue;
    }
    const state = arcState(f);
    for (let i = 0; i + 1 < docs.length; i++) {
      raw.push({
        key: `${f.finding_id}:${docs[i]}`,
        findingId: f.finding_id,
        subject: f.subject,
        from: docs[i],
        to: docs[i + 1],
        side: state === "agree" ? "below" : "above",
        state,
      });
    }
  }

  raw.sort((a, b) => ARC_ORDER[a.state] - ARC_ORDER[b.state] || a.findingId.localeCompare(b.findingId));
  const depth = new Map<string, number>();
  const arcs = raw.map((arc) => {
    const slot = `${arc.side}:${arc.from}:${arc.to}`;
    const level = depth.get(slot) ?? 0;
    depth.set(slot, level + 1);
    return { ...arc, level };
  });
  return { nodes: ordered.map((meta) => ({ meta, unique: unique.get(meta.doc_id) ?? 0 })), arcs };
}

// -- the page's headline: the finding, in a sentence -----------------------------

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function headlineFor(result: AnalysisResult): { title: string; sub: string } {
  const h = verifierHeadline(result);
  const judged = result.trace.some((s) => s.agent === "judge" && s.status === "OK");
  const genuine = result.findings.filter((f) => f.kind === "CONTRADICTION" && verdictOf(f) === "contradiction").length;

  if (result.status === "FAILED")
    return { title: "The analysis did not finish", sub: result.error ?? "An agent failed." };
  if (!judged)
    return {
      title: result.documents.length ? `Reading ${plural(result.documents.length, "source")}` : "Reading the sources",
      sub: "Each agent's work appears below as it finishes.",
    };
  if (!h.ran)
    return {
      title: h.candidates
        ? `${plural(h.candidates, "possible contradiction")} found`
        : "No possible contradictions found",
      sub: h.candidates
        ? "The verifier is now checking each one for differences in timing, units and stated conditions."
        : "The judge found nothing for the verifier to check.",
    };

  const title = genuine
    ? `The sources genuinely disagree on ${plural(genuine, "point")}`
    : "No genuine contradictions between these sources";
  let sub: string;
  if (!h.candidates) sub = "The judge found no candidate contradictions.";
  else if (h.overruled)
    sub = `The verifier overruled ${h.overruled} of ${plural(h.candidates, "apparent clash", "apparent clashes")}: ${h.downgraded} explained by timing or conditions, ${h.rejected} rejected.`;
  else
    sub = `All ${plural(h.candidates, "apparent clash", "apparent clashes")} held up when the verifier checked ${h.candidates === 1 ? "it" : "them"}.`;
  if (h.unverified) sub += ` ${plural(h.unverified, "candidate")} could not be verified.`;
  return { title, sub };
}

// -- run totals -------------------------------------------------------------------

export interface RunTotals {
  ms: number;
  calls: number;
  tokens: number;
  selfCorrections: number;
  secondLooks: number;
  settledInPython: number;
  quotaWaitS: number;
}

/** One run in numbers: what the six stages cost together. Stages run one after another. */
export function runTotals(trace: TraceStep[]): RunTotals {
  const n = (v: unknown) => Number(v ?? 0) || 0;
  return trace.reduce<RunTotals>(
    (t, s) => ({
      ms: t.ms + n(s.duration_ms),
      calls: t.calls + s.llm_calls,
      tokens: t.tokens + n(s.prompt_tokens) + n(s.output_tokens),
      selfCorrections: t.selfCorrections + s.retries,
      secondLooks: t.secondLooks + n(s.detail.context_requests),
      settledInPython: t.settledInPython + n(s.detail.deterministic_rejections),
      quotaWaitS: t.quotaWaitS + n(s.detail.quota_wait_s),
    }),
    { ms: 0, calls: 0, tokens: 0, selfCorrections: 0, secondLooks: 0, settledInPython: 0, quotaWaitS: 0 },
  );
}

const WORD = /[A-Za-z][A-Za-z0-9'-]*/g;

/**
 * Subjects are lower-cased for matching; this gives them back their capitals.
 * A word takes the casing the sources use for it ("lfp" -> "LFP", "ev" -> "EV",
 * "china" -> "China"), counted only where the capital is not just the start of
 * a sentence. Mirrors display_subject in backend/report/export.py.
 */
export function caseMap(texts: string[]): Map<string, string> {
  const counts = new Map<string, Map<string, number>>();
  for (const text of texts) {
    for (const sentence of text.split(/(?<=[.!?])\s+/)) {
      const words = sentence.match(WORD) ?? [];
      words.forEach((word, i) => {
        if (word === word.toLowerCase()) return;
        const acronym = word === word.toUpperCase() && word.length > 1;
        if (i === 0 && !acronym) return;
        const key = word.toLowerCase();
        const forms = counts.get(key) ?? new Map<string, number>();
        forms.set(word, (forms.get(word) ?? 0) + 1);
        counts.set(key, forms);
      });
    }
  }
  const best = new Map<string, string>();
  for (const [key, forms] of counts) {
    best.set(key, [...forms.entries()].sort((a, b) => b[1] - a[1])[0][0]);
  }
  return best;
}

export function restoreCase(subject: string, map: Map<string, string>): string {
  return subject
    .split(" ")
    .map((w) => map.get(w.toLowerCase()) ?? w)
    .join(" ");
}

/** The result with display casing applied to every subject a reader sees. */
export function withDisplaySubjects(result: AnalysisResult): AnalysisResult {
  const map = caseMap(result.claims.map((c) => c.quote));
  if (map.size === 0) return result;
  return {
    ...result,
    findings: result.findings.map((f) => ({ ...f, subject: restoreCase(f.subject, map) })),
    matrix: result.matrix.map((r) => ({ ...r, subject: restoreCase(r.subject, map) })),
  };
}


// --------------------------------------------------------------------------
// Check an AI answer: a worked example with planted mistakes
// --------------------------------------------------------------------------

const NUMBER = /\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?/g;

/** The quote with its first figure (not a year) raised by about 15%. */
export function bumpFigure(quote: string): { text: string; figure: string } | null {
  for (const m of quote.matchAll(NUMBER)) {
    const raw = m[0];
    const value = Number(raw.replace(/,/g, ""));
    if (!raw.includes(".") && !raw.includes(",") && value >= 1900 && value <= 2100) continue;
    if (value === 0) continue;
    const decimals = raw.includes(".") ? raw.split(".")[1].length : 0;
    let next = Number((value * 1.15).toFixed(decimals));
    if (next === value) next = value + (decimals ? 10 ** -decimals : 1);
    const figure = raw.includes(",")
      ? next.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
      : next.toFixed(decimals);
    const at = m.index ?? 0;
    const before = /[$€£]$/.exec(quote.slice(0, at))?.[0] ?? "";
    const after = /^(?:\/?[A-Za-z%]+|\s(?:million|billion|trillion|tonnes|per cent|TWh|GWh|MWh|kWh|Mt|kt)\b)?/.exec(quote.slice(at + raw.length))?.[0] ?? "";
    return { text: quote.slice(0, at) + figure + quote.slice(at + raw.length), figure: before + figure + after };
  }
  return null;
}

/** The quote with two words from its middle left out: close, but not verbatim. */
export function reword(quote: string): string {
  const words = quote.split(/\s+/);
  if (words.length < 7) return quote;
  const at = Math.floor(words.length / 2) - 1;
  return [...words.slice(0, at), ...words.slice(at + 2)].join(" ");
}

/**
 * An answer such as another assistant might give about these documents, built
 * from this analysis's own quotes, with three planted mistakes: a changed
 * figure, a quote credited to the wrong source and a reworded quote. It lets a
 * first-time user see every verdict the checker gives.
 */
export function exampleAnswer(findings: Finding[], metas: DocumentMeta[]): string | null {
  const name = (id: string) => sourceName(metas.find((m) => m.doc_id === id));
  const rank = (f: Finding) => (f.kind === "CONTRADICTION" ? 0 : f.kind === "CONSENSUS" ? 1 : 2);
  const seen = new Set<string>();
  const refs = findings
    .filter((f) => f.verifier_status !== "REJECTED")
    .sort((a, b) => rank(a) - rank(b))
    .flatMap((f) => f.evidence)
    .filter((r) => r.quote.length >= 30 && r.quote.split(/\s+/).length >= 6 && !seen.has(r.quote) && seen.add(r.quote));
  if (refs.length < 4 || metas.length < 2) return null;

  const used = new Set<EvidenceRef>();
  const take = (ok: (r: EvidenceRef) => boolean) => {
    const r = refs.find((x) => !used.has(x) && ok(x));
    if (r) used.add(r);
    return r;
  };
  const lines = ["Here is how the sources compare:", ""];

  const plain = take(() => true)!;
  lines.push(`- ${name(plain.doc_id)} writes: "${plain.quote}"`);

  const numeric = take((r) => bumpFigure(r.quote) !== null);
  if (numeric) {
    const bumped = bumpFigure(numeric.quote)!;
    lines.push(`- ${name(numeric.doc_id)} writes: "${bumped.text}"`);
    lines.push(`- In short, ${name(numeric.doc_id)} puts the figure at ${bumped.figure}.`);
  }

  const moved = take(() => true);
  if (moved) {
    const other = metas.find((m) => m.doc_id !== moved.doc_id)!;
    lines.push(`- ${sourceName(other)} writes: "${moved.quote}"`);
  }

  const loose = take((r) => r.quote.split(/\s+/).length >= 7);
  if (loose) lines.push(`- ${name(loose.doc_id)} writes: "${reword(loose.quote)}"`);

  return lines.join("\n");
}
