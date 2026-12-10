import { useChangedFrom } from "../hooks";
import { cleanProse, verificationLabel } from "../logic";
import type { Claim, DocumentMeta, Finding, IngestedDocument } from "../types";
import { EvidencePanel } from "./Evidence";
import { Badge, Card, cx, findingAnchor, Pct, TypeBadge } from "./ui";

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * A contradiction candidate: what the sources say, how it was ruled, and the
 * evidence side by side. The verifier's ruling leads; the judge's original
 * call is shown when the verifier changed it.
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
  const label = verificationLabel(finding, verifierRan);
  const ruled = useChangedFrom(finding.verifier_status, "NOT_CHECKED");
  const changedType =
    finding.original_contradiction_type && finding.original_contradiction_type !== finding.contradiction_type;
  const reason = cleanProse(finding.verifier_reason || finding.rationale);

  return (
    <Card id={findingAnchor(finding.finding_id)} className={cx("p-5", ruled && "just-ruled")}>
      <div className="flex flex-wrap items-center gap-2">
        <TypeBadge type={finding.contradiction_type} />
        <Badge tone={label.tone}>{label.text}</Badge>
        <span className="ml-auto text-xs text-slate-500">
          confidence <Pct value={finding.confidence} />
        </span>
      </div>

      <h3 className="mt-3 text-base font-semibold">{capital(finding.subject)}</h3>

      {changedType && (
        <p className="mt-1 text-sm text-slate-500">
          Judge flagged <span className="font-medium text-slate-700">{finding.original_contradiction_type}</span>
          {" → "}verifier ruled <span className="font-medium text-slate-700">{finding.contradiction_type}</span>
          {finding.original_confidence != null && (
            <> (judge confidence <Pct value={finding.original_confidence} />)</>
          )}
        </p>
      )}

      {reason && <p className="mt-2 text-sm text-slate-700">{reason}</p>}

      <div className="mt-4">
        <EvidencePanel finding={finding} claims={claims} metas={metas} documents={documents} />
      </div>
    </Card>
  );
}
