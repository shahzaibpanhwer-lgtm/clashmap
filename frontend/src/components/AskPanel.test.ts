import { describe, expect, it } from "vitest";
import type { Finding } from "../types";
import { suggestedQuestions } from "./AskPanel";

const f = (subject: string, kind: Finding["kind"], verifier_status: Finding["verifier_status"]): Finding => ({
  finding_id: subject, kind, subject, verifier_status, contradiction_type: null, claim_ids: [], evidence: [],
  confidence: 1, rationale: "", verifier_reason: null, original_contradiction_type: null, original_confidence: null,
});

describe("suggestedQuestions", () => {
  it("asks about the live contradictions first, never the rejected ones", () => {
    const qs = suggestedQuestions([
      f("Rejected thing", "CONTRADICTION", "REJECTED"),
      f("2027 Gold price", "CONTRADICTION", "CONFIRMED"),
      f("Shared view", "CONSENSUS", "NOT_CHECKED"),
    ]);
    expect(qs).toEqual([
      "What do the sources say about 2027 gold price, and why do they differ?",
      "Where do all the sources agree?",
    ]);
  });
});
