import { describe, expect, it } from "vitest";
import {
  bucketFindings,
  checkUploads,
  cleanProse,
  evidenceColumns,
  highlightQuote,
  stageSummary,
  verificationLabel,
  verifierHeadline,
} from "./logic";
import type { AnalysisResult, Claim, Finding, IngestedDocument, TraceStep } from "./types";

const finding = (id: string, over: Partial<Finding> = {}): Finding => ({
  finding_id: id,
  kind: "CONTRADICTION",
  contradiction_type: "NUMERIC",
  subject: id,
  claim_ids: [],
  evidence: [],
  confidence: 0.8,
  rationale: "",
  verifier_status: "CONFIRMED",
  verifier_reason: null,
  original_contradiction_type: null,
  original_confidence: null,
  ...over,
});

const step = (agent: TraceStep["agent"], over: Partial<TraceStep> = {}): TraceStep => ({
  step_index: 0,
  agent,
  status: "OK",
  started_at: "",
  finished_at: null,
  duration_ms: 10,
  inputs_count: 0,
  outputs_count: 0,
  model: null,
  prompt_tokens: null,
  output_tokens: null,
  llm_calls: 0,
  retries: 0,
  message: "",
  detail: {},
  error: null,
  ...over,
});

const result = (findings: Finding[], trace: TraceStep[] = []): AnalysisResult =>
  ({ findings, trace } as unknown as AnalysisResult);

describe("bucketFindings", () => {
  it("sorts every finding into exactly one bucket, strongest contradictions first", () => {
    const b = bucketFindings([
      finding("weak", { confidence: 0.6 }),
      finding("strong", { confidence: 0.95 }),
      finding("unverified", { verifier_status: "NOT_CHECKED", confidence: 0.7 }),
      finding("explained", { verifier_status: "DOWNGRADED" }),
      finding("rejected", { verifier_status: "REJECTED" }),
      finding("agree", { kind: "CONSENSUS", contradiction_type: null }),
      finding("only", { kind: "UNIQUE", contradiction_type: null }),
    ]);
    expect(b.contradictions.map((f) => f.finding_id)).toEqual(["strong", "unverified", "weak"]);
    expect(b.explained.map((f) => f.finding_id)).toEqual(["explained"]);
    expect(b.rejected.map((f) => f.finding_id)).toEqual(["rejected"]);
    expect(b.consensus).toHaveLength(1);
    expect(b.unique).toHaveLength(1);
  });
});

describe("verifierHeadline", () => {
  it("counts what the verifier overruled: downgraded plus rejected", () => {
    const h = verifierHeadline(
      result(
        [
          finding("a"),
          finding("b", { verifier_status: "DOWNGRADED" }),
          finding("c", { verifier_status: "REJECTED" }),
          finding("d", { kind: "CONSENSUS", verifier_status: "NOT_CHECKED" }),
        ],
        [step("verifier", { detail: { deterministic_rejections: 1 } })],
      ),
    );
    expect(h).toMatchObject({
      ran: true, candidates: 3, confirmed: 1, downgraded: 1, rejected: 1, overruled: 2, deterministic: 1,
    });
  });

  it("knows when the verifier has not run yet", () => {
    expect(verifierHeadline(result([finding("a", { verifier_status: "NOT_CHECKED" })])).ran).toBe(false);
  });
});

describe("verificationLabel", () => {
  it("says 'awaiting' while the verifier runs and 'unverified' after", () => {
    const f = finding("a", { verifier_status: "NOT_CHECKED" });
    expect(verificationLabel(f, false).text).toBe("Awaiting verification");
    expect(verificationLabel(f, true).text).toBe("Unverified");
  });
});

describe("highlightQuote", () => {
  const paragraph = { paragraph_index: 3, text: "Intro. Gold averages $3,450/oz in 2027. Outro.", char_start: 100, char_end: 146 };

  it("uses the grounded document offsets when they fall inside the paragraph", () => {
    const { segments, found } = highlightQuote(paragraph, "ignored", 107, 139);
    expect(found).toBe(true);
    expect(segments).toEqual([
      { text: "Intro. ", mark: false },
      { text: "Gold averages $3,450/oz in 2027.", mark: true },
      { text: " Outro.", mark: false },
    ]);
  });

  it("falls back to a case- and quote-mark-insensitive search", () => {
    const p = { ...paragraph, text: "We said “gold WILL rise” today." };
    const { segments } = highlightQuote(p, '"gold will rise"');
    expect(segments.find((s) => s.mark)?.text).toBe("“gold WILL rise”");
  });

  it("shows the paragraph unmarked rather than guessing", () => {
    const { segments, found } = highlightQuote(paragraph, "not in there");
    expect(found).toBe(false);
    expect(segments).toEqual([{ text: paragraph.text, mark: false }]);
  });

  it("ignores offsets that point outside the paragraph", () => {
    expect(highlightQuote(paragraph, "Outro.", 5, 20).segments.find((s) => s.mark)?.text).toBe("Outro.");
  });
});

describe("evidenceColumns", () => {
  it("gives one column per cited source, in document order", () => {
    const claim = (id: string, doc: string, p: number) => ({ claim_id: id, doc_id: doc, paragraph_index: p }) as Claim;
    const claims = new Map([["b1", claim("b1", "b", 0)], ["a1", claim("a1", "a", 1)], ["a2", claim("a2", "a", 2)]]);
    const metas = ["a", "b", "c"].map((doc_id) => ({ doc_id, title: doc_id }) as IngestedDocument["meta"]);
    const docA = { meta: metas[0], text: "", paragraphs: [{ paragraph_index: 1, text: "p1", char_start: 0, char_end: 2 }] };
    const columns = evidenceColumns(
      finding("f", { claim_ids: ["b1", "a1", "a2"] }), claims, metas, new Map([["a", docA]]),
    );
    expect(columns.map((c) => c.meta.doc_id)).toEqual(["a", "b"]);
    expect(columns[0].items.map((i) => i.claim.claim_id)).toEqual(["a1", "a2"]);
    expect(columns[0].items[0].paragraph?.text).toBe("p1");
    expect(columns[0].items[1].paragraph).toBeNull();
    expect(columns[1].items[0].document).toBeNull();
  });
});

describe("stageSummary", () => {
  it("describes each agent in one line from its trace detail", () => {
    expect(stageSummary(step("aligner", { detail: { pairs_if_blind: 496, pairs_considered: 44, groups_confirmed: 8 } })))
      .toBe("496 possible pairs → 44 compared → 8 groups");
    expect(stageSummary(step("verifier", { detail: { candidates: 6, confirmed: 4, downgraded: 2, rejected: 0, not_checked: 0 } })))
      .toBe("4 confirmed · 2 explained · 0 rejected");
  });
});

describe("checkUploads", () => {
  const file = (name: string, size = 10) => new File(["x".repeat(size)], name);
  it("mirrors the server's rules", () => {
    expect(checkUploads([file("a.pdf")])).toMatch(/at least 2/);
    expect(checkUploads([file("a.pdf"), file("b.docx")])).toMatch(/unsupported type/);
    expect(checkUploads([file("a.pdf"), file("b.md", 0)])).toMatch(/empty/);
    expect(checkUploads([file("a.pdf"), file("b.md")])).toBeNull();
    expect(checkUploads(["a", "b", "c", "d", "e"].map((x) => file(`${x}.txt`)))).toMatch(/at most 4/);
  });
});

describe("cleanProse", () => {
  it("drops internal claim id citations", () => {
    expect(cleanProse("Aurum (gold_2027_a_c06) and Meridian (gold_2027_c_c04, gold_2027_c_c05) agree.")).toBe(
      "Aurum and Meridian agree.",
    );
    expect(cleanProse("Prices fell (sharply) in 2026.")).toBe("Prices fell (sharply) in 2026.");
    expect(cleanProse(null)).toBe("");
  });
});
