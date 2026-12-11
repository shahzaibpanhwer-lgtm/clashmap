import { motion } from "motion/react";
import { cleanProse, rulingState } from "../logic";
import type { Claim, DocumentMeta, Finding, IngestedDocument } from "../types";
import { EvidencePanel } from "./Evidence";
import { VerifierTrail } from "./VerifierTrail";
import { capital, EASE, findingAnchor, Pct, Stamp, TypeLabel } from "./ui";

/**
 * A contradiction candidate: what the sources say, how it was ruled, and the
 * evidence side by side. The card keeps its identity (layoutId) when the
 * verifier moves it from "Contradictions" to "Explained", so it glides there.
 */
export function FindingCard({
  finding,
  verifierRan,
  claims,
  metas,
  documents,
}: {
  finding: Finding;
  verifierRan: boolean;
  claims: Map<string, Claim>;
  metas: DocumentMeta[];
  documents: Map<string, IngestedDocument>;
}) {
  const state = rulingState(finding, verifierRan);
  const standing = state !== "explained" && state !== "rejected";
  const changedType =
    finding.original_contradiction_type && finding.original_contradiction_type !== finding.contradiction_type;
  const reason = cleanProse(finding.verifier_reason || finding.rationale, metas);

  return (
    <motion.article
      layoutId={finding.finding_id}
      layout="position"
      id={findingAnchor(finding.finding_id)}
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.55, ease: EASE, layout: { duration: 0.7, ease: EASE } }}
      className="scroll-mt-8 py-6 first:pt-0 [&+&]:border-t [&+&]:border-rule"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <TypeLabel type={finding.contradiction_type} standing={standing} />
        <Stamp state={state} />
        <span className="ml-auto text-[13px] text-pencil">
          Confidence <span className="font-bold text-ink"><Pct value={finding.confidence} /></span>
        </span>
      </div>

      <h3 className="mt-3 text-[20px] font-bold leading-snug tracking-[-0.01em]">{capital(finding.subject)}</h3>

      {changedType && (
        <p className="mt-1.5 text-[14px] text-pencil">
          The judge called it <span className="font-bold text-clash">{capital(finding.original_contradiction_type!.toLowerCase())}</span>
          {finding.original_confidence != null && (
            <> at <Pct value={finding.original_confidence} /></>
          )}
          ; the verifier ruled it <span className="font-bold text-steel">{capital(finding.contradiction_type!.toLowerCase())}</span>.
        </p>
      )}

      {reason && <p className="mt-2 max-w-[75ch] text-[15px] leading-relaxed text-ink/80">{reason}</p>}
      <VerifierTrail trail={finding.verifier_trail} metas={metas} />

      <div className="mt-5">
        <EvidencePanel finding={finding} claims={claims} metas={metas} documents={documents} />
      </div>
    </motion.article>
  );
}
