import { sourceName } from "../logic";
import type { Claim, DocumentMeta, MatrixRow, MatrixVerdict } from "../types";
import { prettyDate } from "./ClashMap";
import { capital, cx, TypeLabel } from "./ui";
import { useOpenFinding } from "./workspace";

const VERDICT: Record<MatrixVerdict, { label: string; mark: string }> = {
  contradiction: { label: "Contradiction", mark: "bg-clash" },
  explained: { label: "Explained", mark: "bg-steel" },
  consensus: { label: "Agreement", mark: "bg-agree" },
  unique: { label: "One source", mark: "bg-faint" },
  rejected: { label: "Rejected", mark: "bg-rule" },
};

const clip = (s: string, n = 150) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** Who says what on each subject. Click a row to jump to its evidence. */
export function Matrix({ rows, metas, claims }: { rows: MatrixRow[]; metas: DocumentMeta[]; claims: Map<string, Claim> }) {
  const open = useOpenFinding();
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] border-collapse text-[14px]">
        <thead>
          <tr className="border-b border-ink text-left align-bottom">
            <th className="w-60 py-2 pr-4 font-bold">Subject</th>
            {metas.map((m) => (
              <th key={m.doc_id} className="px-4 py-2 font-bold">
                {sourceName(m)}
                <span className="block text-[13px] font-medium text-pencil">{prettyDate(m.published)}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const v = VERDICT[row.verdict];
            return (
              <tr
                key={row.row_id}
                onClick={() => open(row.finding_id)}
                className={cx(
                  "cursor-pointer border-b border-rule align-top transition-colors hover:bg-wash",
                  row.verdict === "rejected" && "text-faint",
                )}
              >
                <td className="py-3 pr-4">
                  <div className="flex items-start gap-3">
                    <span className={cx("mt-1.5 h-3 w-1 shrink-0 rounded-full", v.mark)} title={v.label} />
                    <div>
                      <p className={cx("font-semibold leading-snug", row.verdict === "rejected" && "line-through")}>
                        {capital(row.subject)}
                      </p>
                      <p className="mt-0.5 flex gap-2 text-[13px] text-pencil">
                        {v.label}
                        {(row.verdict === "contradiction" || row.verdict === "explained") && (
                          <TypeLabel type={row.contradiction_type} standing={row.verdict === "contradiction"} />
                        )}
                      </p>
                    </div>
                  </div>
                </td>
                {metas.map((m) => {
                  const ids = row.cells[m.doc_id] ?? [];
                  return (
                    <td key={m.doc_id} className="px-4 py-3 leading-snug text-ink/80">
                      {ids.length === 0 ? (
                        <span className="text-rule">—</span>
                      ) : (
                        ids.map((id) => (
                          <p key={id} className="[&+&]:mt-1.5">
                            {clip(claims.get(id)?.text ?? "")}
                          </p>
                        ))
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
