import type {
  Accepted,
  Answer,
  AnswerCheck,
  AnalysisResult,
  AnalysisSummary,
  IngestedDocument,
  Health,
  SampleInfo,
} from "./types";

/** An API error carrying the server's own explanation (FastAPI `detail`). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(0, "Cannot reach the ClashMap server. Is the API running on port 8000?");
  }
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not JSON: keep the status line */
    }
    throw new ApiError(response.status, message);
  }
  return (await response.json()) as T;
}

export const api = {
  health: () => request<Health>("/health"),
  /** The finished report: a Markdown download, or a printable page (Save as PDF). */
  reportUrl: (id: string, format: "md" | "html") => `/api/analyses/${encodeURIComponent(id)}/report.${format}`,
  samples: () => request<SampleInfo[]>("/samples"),
  ask: (id: string, question: string) =>
    request<Answer>(`/analyses/${encodeURIComponent(id)}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }),
  /** Check another AI's answer: are its quotes and figures in these sources? */
  check: (id: string, answer: string) =>
    request<AnswerCheck>(`/analyses/${encodeURIComponent(id)}/check`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answer }),
    }),
  list: (limit = 20) => request<AnalysisSummary[]>(`/analyses?limit=${limit}`),
  get: (id: string) => request<AnalysisResult>(`/analyses/${encodeURIComponent(id)}`),
  documents: (id: string) =>
    request<IngestedDocument[]>(`/analyses/${encodeURIComponent(id)}/documents`),
  runSample: (topic: string, mode: "live" | "replay") =>
    request<Accepted>(`/analyses/sample/${encodeURIComponent(topic)}?mode=${mode}`, {
      method: "POST",
    }),
  upload: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return request<Accepted>("/analyses", { method: "POST", body: form });
  },
};
