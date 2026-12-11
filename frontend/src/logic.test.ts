import { describe, expect, it } from "vitest";
import {
  bucketFindings,
  checkUploads,
  fileKind,
  mergeUploads,
  runTotals,
  clashMapLayout,
  cleanProse,
  figureLabel,
  headlineFor,
  rulingState,
  evidenceColumns,
  highlightQuote,
  stageSummary,
  verifierHeadline,
  caseMap,
  restoreCase,
  bumpFigure,
  reword,
  exampleAnswer,
} from "./logic";
import type { AnalysisResult, Claim, DocumentMeta, Finding, IngestedDocument, TraceStep } from "./types";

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

describe("mergeUploads", () => {
  const f = (name: string, size = 10) => new File(["x".repeat(size)], name);
  it("adds files picked in a second go and replaces a name chosen again", () => {
    const merged = mergeUploads([f("a.pdf"), f("b.md")], [f("c.txt"), f("a.pdf", 20)]);
    expect(merged.map((x) => x.name)).toEqual(["a.pdf", "b.md", "c.txt"]);
    expect(merged[0].size).toBe(20);
  });
});

describe("fileKind", () => {
  it("gives a short badge for each accepted type", () => {
    expect(["r.pdf", "r.MD", "r.markdown", "r.text", "r.json"].map(fileKind)).toEqual(["PDF", "MD", "MD", "TXT", "JSON"]);
  });
});

describe("figureLabel", () => {
  const claim = (over: Partial<Claim>): Claim => ({ value: null, unit: null, norm_value: null, norm_unit: null, quote: "", ...over }) as Claim;
  it("shows the normalised figure", () => {
    expect(figureLabel(claim({ norm_value: 1180, norm_unit: "tonne", quote: "1.18kt" }))).toBe("1,180 tonne");
    expect(figureLabel(claim({ norm_value: 3450, norm_unit: "usd_per_oz", quote: "$3,450/oz" }))).toBe("3,450 usd per oz");
  });
  it("shows the source's own figure for a price per weight not quoted in ounces", () => {
    const lithium = claim({ value: 14000, unit: "usd per tonne", norm_value: 0.435, norm_unit: "usd_per_oz", quote: "$14,000 per tonne" });
    expect(figureLabel(lithium)).toBe("14,000 usd per tonne");
    expect(figureLabel(claim({ norm_value: 0.4, norm_unit: "usd_per_oz", quote: "$14,000 per tonne" }))).toBeNull();
  });
});

describe("cleanProse", () => {
  it("drops internal claim id citations", () => {
    expect(cleanProse("Aurum (gold_2027_a_c06) and Meridian (gold_2027_c_c04, gold_2027_c_c05) agree.")).toBe(
      "Aurum and Meridian agree.",
    );
    expect(cleanProse("Prices fell (sharply) in 2026.")).toBe("Prices fell (sharply) in 2026.");
    expect(cleanProse(null)).toBe("");
    expect(cleanProse("Aurum Capital Research (gold_2027_a), and Meridian (gold_2027_c) agree.")).toBe(
      "Aurum Capital Research, and Meridian agree.",
    );
  });

  it("names the source where the model used a bare document id", () => {
    const metas = [
      { doc_id: "ev_2027_northline", title: "Quarterly Update", source_name: null },
      { doc_id: "report", title: "Annual Report", source_name: "Halden" },
    ] as unknown as DocumentMeta[];
    expect(cleanProse("Ev_2027_northline states 2030, after ev_2027_northline_c03.", metas)).toBe(
      "Quarterly Update states 2030, after ev_2027_northline_c03.",
    );
    // An id without an underscore is an ordinary word and is left alone.
    expect(cleanProse("The report says so.", metas)).toBe("The report says so.");
  });
});

const meta = (doc_id: string, published: string | null) =>
  ({ doc_id, title: doc_id, source_name: doc_id.toUpperCase(), published }) as never;
const claim = (claim_id: string, doc_id: string) => ({ claim_id, doc_id }) as Claim;

describe("clashMapLayout", () => {
  const claims = new Map(
    [claim("a1", "a"), claim("b1", "b"), claim("c1", "c"), claim("a2", "a"), claim("c2", "c")].map((c) => [c.claim_id, c]),
  );
  const metas = [meta("c", "2026-06-01"), meta("a", "2026-01-01"), meta("b", "2026-03-01")];

  it("orders sources oldest first and nests arcs between the same pair", () => {
    const { nodes, arcs } = clashMapLayout(
      metas,
      [
        finding("f1", { claim_ids: ["a1", "b1"] }),
        finding("f2", { claim_ids: ["a2", "b1"], verifier_status: "DOWNGRADED" }),
        finding("f3", { kind: "CONSENSUS", claim_ids: ["a1", "c1"] }),
        finding("f4", { kind: "UNIQUE", claim_ids: ["c2"] }),
      ],
      claims,
    );
    expect(nodes.map((n) => n.meta.doc_id)).toEqual(["a", "b", "c"]);
    expect(nodes[2].unique).toBe(1);
    const f1 = arcs.find((a) => a.findingId === "f1")!;
    const f2 = arcs.find((a) => a.findingId === "f2")!;
    expect([f1.from, f1.to, f1.state, f1.level]).toEqual([0, 1, "clash", 0]);
    expect([f2.state, f2.level]).toEqual(["explained", 1]);
    expect(arcs.find((a) => a.findingId === "f3")).toMatchObject({ from: 0, to: 2, side: "below", state: "agree" });
  });

  it("joins a three-source finding between neighbours only", () => {
    const { arcs } = clashMapLayout(metas, [finding("f", { claim_ids: ["c1", "a1", "b1"], verifier_status: "NOT_CHECKED" })], claims);
    expect(arcs.map((a) => [a.from, a.to, a.state])).toEqual([
      [0, 1, "checking"],
      [1, 2, "checking"],
    ]);
  });
});

describe("headlineFor", () => {
  const docs = [meta("a", null), meta("b", null)];
  const run = (findings: Finding[], trace: TraceStep[]) =>
    ({ findings, trace, documents: docs, status: "RUNNING", error: null }) as unknown as AnalysisResult;

  it("follows the pipeline from reading to the verified finding", () => {
    expect(headlineFor(run([], [step("ingest")])).title).toBe("Reading 2 sources");
    const candidates = [finding("x", { verifier_status: "NOT_CHECKED" }), finding("y", { verifier_status: "NOT_CHECKED" })];
    expect(headlineFor(run(candidates, [step("judge")])).title).toBe("2 possible contradictions found");
    const ruled = [finding("x"), finding("y", { verifier_status: "DOWNGRADED" })];
    const done = headlineFor(run(ruled, [step("judge"), step("verifier")]));
    expect(done.title).toBe("The sources genuinely disagree on 1 point");
    expect(done.sub).toBe("The verifier overruled 1 of 2 apparent clashes: 1 explained by timing or conditions, 0 rejected.");
  });

  it("says so plainly when nothing holds up", () => {
    const done = headlineFor(run([finding("x", { verifier_status: "REJECTED" })], [step("judge"), step("verifier")]));
    expect(done.title).toBe("No genuine contradictions between these sources");
  });
});

describe("rulingState", () => {
  it("distinguishes waiting from unverified", () => {
    expect(rulingState(finding("x", { verifier_status: "NOT_CHECKED" }), false)).toBe("checking");
    expect(rulingState(finding("x", { verifier_status: "NOT_CHECKED" }), true)).toBe("unverified");
  });
});

describe("runTotals", () => {
  it("adds up time, calls, tokens and the verifier's extra work across stages", () => {
    const totals = runTotals([
      step("extractor", { duration_ms: 1500, llm_calls: 3, prompt_tokens: 1000, output_tokens: 200, retries: 1, detail: { quota_wait_s: 2 } }),
      step("verifier", { duration_ms: 500, llm_calls: 2, prompt_tokens: 300, output_tokens: null, detail: { context_requests: 1, deterministic_rejections: 2 } }),
    ]);
    expect(totals).toEqual({ ms: 2000, calls: 5, tokens: 1500, selfCorrections: 1, secondLooks: 1, settledInPython: 2, quotaWaitS: 2 });
  });

  it("is all zero for an empty trace", () => {
    expect(runTotals([]).calls).toBe(0);
  });
});

describe("display subjects", () => {
  it("gives subjects back the capitals the sources use", () => {
    const map = caseMap([
      "Lithium iron phosphate (LFP) cells will keep gaining share.",
      "European EV sales growth will slow down in 2027.",
      "Vehicle prices outside China are still too high.",
      "Global sales rose.",
    ]);
    expect(restoreCase("lfp battery market share", map)).toBe("LFP battery market share");
    expect(restoreCase("european ev sales growth", map)).toBe("european EV sales growth");
    expect(restoreCase("vehicle prices outside china", map)).toBe("vehicle prices outside China");
    // a capital only at the start of a sentence is not a proper noun
    expect(restoreCase("global sales", map)).toBe("global sales");
  });
});

describe("check an AI answer: example", () => {
  const meta = (doc_id: string, source_name: string): DocumentMeta =>
    ({ doc_id, title: source_name, source_name, published: null, filename: null, media_type: null, paragraph_count: 3 }) as DocumentMeta;
  const ref = (doc_id: string, quote: string) => ({ claim_id: quote.slice(0, 5), doc_id, quote, paragraph_index: 0, char_start: null, char_end: null });
  const metas = [meta("h", "Halden"), meta("c", "Corvex")];
  const findings = [
    finding("x1", {
      evidence: [
        ref("h", "Global electric vehicle sales will reach 24 million units in 2027."),
        ref("c", "We now model the average battery pack price at $78/kWh in 2027."),
      ],
    }),
    finding("c1", {
      kind: "CONSENSUS",
      evidence: [
        ref("h", "The main bottleneck for adoption is charging infrastructure, not batteries."),
        ref("c", "LFP chemistry continues to win share in both cars and storage."),
      ],
    }),
  ];

  it("raises the first figure that is not a year, keeping its format", () => {
    expect(bumpFigure("sales of 24 million units in 2027")).toEqual({ text: "sales of 28 million units in 2027", figure: "28 million" });
    expect(bumpFigure("a price of $14,000 per tonne")?.figure).toBe("$16,100");
    expect(bumpFigure("capacity of 2.4 TWh")?.figure).toBe("2.8 TWh");
    expect(bumpFigure("only in 2027")).toBeNull();
  });

  it("rewords by leaving out two middle words", () => {
    expect(reword("one two three four five six seven eight")).toBe("one two three six seven eight");
    expect(reword("too short to change")).toBe("too short to change");
  });

  it("plants a changed figure, a swapped source and a reworded quote", () => {
    const text = exampleAnswer(findings, metas)!;
    expect(text).toContain('Halden writes: "Global electric vehicle sales will reach 24 million units in 2027."');
    expect(text).toContain('Corvex writes: "We now model the average battery pack price at $90/kWh in 2027."');
    expect(text).toContain("Corvex puts the figure at $90/kWh.");
    expect(text).toContain('Corvex writes: "The main bottleneck for adoption is charging infrastructure, not batteries."');
    expect(text).toContain('Corvex writes: "LFP chemistry continues to in both cars and storage."');
  });

  it("needs enough quotes to build an example", () => {
    expect(exampleAnswer(findings.slice(0, 1), metas)).toBeNull();
  });
});
