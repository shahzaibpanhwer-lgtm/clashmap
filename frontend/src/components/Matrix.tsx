import { sourceName } from "../logic";
import type { Claim, DocumentMeta, MatrixRow, MatrixVerdict } from "../types";
import { cx, findingAnchor, jumpTo, TypeBadge } from "./ui";

const VERDICT: Record<MatrixVerdict, { label: string; dot: string; row: string }> = {
  contradiction: { label: "Contradiction", dot: "bg-rose-500", row: "" },
  explained: { label: "Explained", dot: "bg-sky-500", row: "" },
  consensus: { label: "Agreement", dot: "bg-emerald-500", row: "" },
  unique: { label: "Single source", dot: "bg-slate-400", row: "" },
  rejected: { label: "Rejected", dot: "bg-slate-300", row: "opacity-60" },
};

const clip = (s: string, n = 140) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** Who says what on each subject. Click a row to jump to its evidence. */
export function Matrix({ rows, metas, claims }: { rows: MatrixRow[]; metas: DocumentMeta[]; claims: Map<string, Claim> }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
      <table className="w-full min-w-[720px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <th className="w-56 px-4 py-2 font-medium">Subject</th>
            {metas.map((m) => (
              <th key={m.doc_id} className="px-4 py-2 font-medium">
                {sourceName(m)}
                <span className="block font-normal normal-case tracking-normal text-slate-400">{m.published}</span>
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
                onClick={() => jumpTo(findingAnchor(row.finding_id))}
                className={cx("cursor-pointer border-b border-slate-100 align-top last:border-0 hover:bg-slate-50", v.row)}
              >
                <td className="px-4 py-3">
                  <div className="flex items-start gap-2">
                    <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", v.dot)} title={v.label} />
                    <div>
                      <p className="font-medium leading-snug">{row.subject}</p>
                      <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-500">
                        {v.label}
                        {row.verdict !== "consensus" && row.verdict !== "unique" && <TypeBadge type={row.contradiction_type} />}
                      </div>
                    </div>
                  </div>
                </td>
                {metas.map((m) => {
                  const ids = row.cells[m.doc_id] ?? [];
                  return (
                    <td key={m.doc_id} className="px-4 py-3 text-slate-600">
                      {ids.length === 0 ? (
                        <span className="text-slate-300">—</span>
                      ) : (
                        ids.map((id) => (
                          <p key={id} className="leading-snug [&+&]:mt-1">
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
