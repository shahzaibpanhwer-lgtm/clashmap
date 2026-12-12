// Mirrors backend/models/schemas.py and backend/app/main.py. Keep in step.

export type FindingKind = "CONSENSUS" | "CONTRADICTION" | "UNIQUE";
export type ContradictionType = "DIRECT" | "NUMERIC" | "TEMPORAL" | "CONDITIONAL";
export type VerifierStatus = "CONFIRMED" | "REJECTED" | "DOWNGRADED" | "NOT_CHECKED";
export type AnalysisStatus = "PENDING" | "RUNNING" | "COMPLETE" | "FAILED";
export type AgentName = "ingest" | "extractor" | "aligner" | "judge" | "verifier" | "reporter";
export type MatrixVerdict = "contradiction" | "explained" | "consensus" | "unique" | "rejected";

export interface DocumentMeta {
  doc_id: string;
  title: string;
  source_name: string | null;
  published: string | null;
  filename: string | null;
  media_type: string | null;
  char_count: number;
  paragraph_count: number;
}

export interface Paragraph {
  paragraph_index: number;
  text: string;
  char_start: number;
  char_end: number;
}

export interface IngestedDocument {
  meta: DocumentMeta;
  text: string;
  paragraphs: Paragraph[];
}

export interface Claim {
  claim_id: string;
  doc_id: string;
  text: string;
  quote: string;
  paragraph_index: number;
  char_start: number | null;
  char_end: number | null;
  subject: string;
  value: number | null;
  unit: string | null;
  time_ref: string | null;
  conditions: string | null;
  stance: string | null;
  norm_value: number | null;
  norm_unit: string | null;
}

export interface ClaimGroup {
  group_id: string;
  claim_ids: string[];
  subject: string;
  similarity: number | null;
  confirmed_by_llm: boolean;
}

export interface EvidenceRef {
  claim_id: string;
  doc_id: string;
  quote: string;
  paragraph_index: number;
  char_start: number | null;
  char_end: number | null;
}

export interface Finding {
  finding_id: string;
  kind: FindingKind;
  contradiction_type: ContradictionType | null;
  subject: string;
  claim_ids: string[];
  evidence: EvidenceRef[];
  confidence: number;
  rationale: string;
  verifier_status: VerifierStatus;
  verifier_reason: string | null;
  original_contradiction_type: ContradictionType | null;
  original_confidence: number | null;
  /** The verifier's steps when it took a second, wider look. */
  verifier_trail?: string[];
}

export interface Takeaway {
  takeaway_id: string;
  text: string;
  rank: number;
  importance: number;
  finding_ids: string[];
}

export interface MatrixRow {
  row_id: string;
  finding_id: string;
  subject: string;
  verdict: MatrixVerdict;
  contradiction_type: ContradictionType | null;
  verifier_status: VerifierStatus;
  cells: Record<string, string[]>;
}

export interface TraceStep {
  step_index: number;
  agent: AgentName;
  status: "RUNNING" | "OK" | "FAILED";
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  inputs_count: number;
  outputs_count: number;
  model: string | null;
  prompt_tokens: number | null;
  output_tokens: number | null;
  llm_calls: number;
  retries: number;
  message: string;
  detail: Record<string, number | string>;
  error: string | null;
}

export interface AnalysisResult {
  analysis_id: string;
  status: AnalysisStatus;
  topic: string | null;
  created_at: string;
  completed_at: string | null;
  documents: DocumentMeta[];
  claims: Claim[];
  groups: ClaimGroup[];
  findings: Finding[];
  executive_summary: string;
  takeaways: Takeaway[];
  matrix: MatrixRow[];
  trace: TraceStep[];
  error: string | null;
  warnings: string[];
  mode: "live" | "replay";
  replay_of: string | null;
}

export interface AnalysisSummary {
  analysis_id: string;
  status: AnalysisStatus;
  topic: string | null;
  mode: string;
  created_at: string;
  completed_at: string | null;
  sources: string[];
  counts: Record<string, number>;
}

export interface SampleInfo {
  topic: string;
  replay_available: boolean;
}

export interface Accepted {
  analysis_id: string;
  status: AnalysisStatus;
  mode: "live" | "replay";
}

export interface Health {
  status: string;
  storage: string;
  api_key_configured: boolean;
  gemini_backend: "api_key" | "vertex";
  llm_ready: boolean;
  models: Record<string, string>;
}

// -- Ask the sources ---------------------------------------------------------------

export interface AnswerCitation {
  doc_id: string;
  paragraph_index: number;
  quote: string;
  source: string;
  published: string | null;
}

export interface Answer {
  question: string;
  answer: string;
  citations: AnswerCitation[];
  sources_disagree: boolean;
  answerable: boolean;
  dropped_citations: number;
  corrected: boolean;
  related_finding_ids: string[];
  model: string;
  paragraphs_searched: number;
}

export type CheckStatus = "verbatim" | "wrong_source" | "reworded" | "not_found";

export interface CheckedItem {
  kind: "quote" | "figure";
  text: string;
  status: CheckStatus;
  line: string;
  named_docs: string[];
  found_doc: string | null;
  paragraph_index: number | null;
  source_text: string | null;
  similarity: number;
}

export interface CoverageItem {
  finding_id: string;
  subject: string;
  verdict: "confirmed" | "explained" | "rejected";
  mentioned: boolean;
  /** The answer line that mentions it. */
  line: string | null;
}

export interface AnswerCheck {
  items: CheckedItem[];
  counts: Record<CheckStatus, number>;
  sources: Record<string, string>;
  /** ClashMap's judged contradictions, and whether the answer mentions each. */
  coverage?: CoverageItem[];
}
