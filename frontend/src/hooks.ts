import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, ApiError } from "./api";
import { isTerminal } from "./logic";
import type { AnalysisResult, IngestedDocument } from "./types";

// -- routing: "#/" home, "#/a/<id>" an analysis. No router dependency. ---------

function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

export function useRoute(): { page: "home" } | { page: "analysis"; id: string } {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const match = hash.match(/^#\/a\/([A-Za-z0-9_-]+)/);
  return match ? { page: "analysis", id: match[1] } : { page: "home" };
}

export function navigate(path: string) {
  window.location.hash = path;
  window.scrollTo({ top: 0 });
}

// -- one analysis, polled until it finishes ------------------------------------

const POLL_MS = 1000;

export interface AnalysisState {
  result: AnalysisResult | null;
  documents: Map<string, IngestedDocument>;
  error: string | null;
}

export function useAnalysis(id: string): AnalysisState {
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [documents, setDocuments] = useState<Map<string, IngestedDocument>>(new Map());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    let haveDocuments = false;
    let failures = 0;
    setResult(null);
    setError(null);
    setDocuments(new Map());

    const tick = async () => {
      try {
        const next = await api.get(id);
        if (cancelled) return;
        setResult(next);
        setError(null);
        failures = 0;
        if (!haveDocuments) {
          try {
            const docs = await api.documents(id);
            if (!cancelled) {
              setDocuments(new Map(docs.map((d) => [d.meta.doc_id, d])));
              haveDocuments = true;
            }
          } catch {
            /* stored with the run; retried on the next tick */
          }
        }
        if (!isTerminal(next.status)) timer = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ApiError && e.status === 404) {
          setError(e.message);
          return; // it will not appear by waiting
        }
        failures += 1;
        setError(e instanceof Error ? e.message : String(e));
        timer = window.setTimeout(tick, Math.min(10_000, POLL_MS * 2 ** failures));
      }
    };
    tick();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [id]);

  return { result, documents, error };
}

/** True for a moment after `value` changes from `from` to anything else. */
export function useChangedFrom<T>(value: T, from: T, ms = 1600): boolean {
  const previous = useRef(value);
  const [flash, setFlash] = useState(false);
  useEffect(() => {
    if (previous.current === from && value !== from) {
      setFlash(true);
      const t = window.setTimeout(() => setFlash(false), ms);
      previous.current = value;
      return () => window.clearTimeout(t);
    }
    previous.current = value;
  }, [value, from, ms]);
  return flash;
}
