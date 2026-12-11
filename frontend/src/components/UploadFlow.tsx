import { AnimatePresence, motion } from "motion/react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { navigate } from "../hooks";
import { ACCEPTED_EXTENSIONS, checkUploads, fileKind, mergeUploads } from "../logic";
import { button, cx, EASE } from "./ui";

/**
 * One way in for the user's own documents, wherever they start from: the hero
 * and header buttons open the file picker, the dropzone further down and a
 * file dragged anywhere onto the page add to the same list. Once there are
 * files, a panel lists them with the server's checks applied before upload.
 */
interface Upload {
  /** Open the system file picker. */
  choose: () => void;
  /** Add files (from a drop) and show the panel. */
  add: (files: FileList | File[]) => void;
}

const UploadContext = createContext<Upload>({ choose: () => {}, add: () => {} });
export const useUpload = () => useContext(UploadContext);

export function UploadIcon({ className = "h-[18px] w-[18px]" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <path d="M12 16V4" />
      <path d="M6 10l6-6 6 6" />
      <path d="M4 20h16" />
    </svg>
  );
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const LIMITS = "Two to four files on one topic · PDF, Markdown, text or JSON · up to 10 MB each";

/** True while files (not text or a dragged image from the page) are being dragged over the window. */
function useFileDrag(onDrop: (files: FileList) => void) {
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      setOver(true);
    };
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setOver(false);
    };
    // Without these the browser opens a dropped file in place of the app.
    const overPage = (e: DragEvent) => {
      if (hasFiles(e)) e.preventDefault();
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current = 0;
      setOver(false);
      if (e.dataTransfer?.files.length) onDrop(e.dataTransfer.files);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", overPage);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", overPage);
      window.removeEventListener("drop", drop);
    };
  }, [onDrop]);
  return over;
}

export function UploadProvider({ children }: { children: ReactNode }) {
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  const add = useCallback((list: FileList | File[]) => {
    const picked = Array.from(list);
    if (!picked.length) return;
    setFiles((current) => mergeUploads(current, picked));
    setServerError(null);
    setOpen(true);
  }, []);
  const choose = useCallback(() => input.current?.click(), []);
  const dragging = useFileDrag(add);

  function close() {
    if (busy) return;
    setOpen(false);
    setFiles([]);
    setServerError(null);
  }

  async function submit() {
    if (checkUploads(files)) return;
    setBusy(true);
    setServerError(null);
    try {
      const accepted = await api.upload(files);
      setOpen(false);
      setFiles([]);
      navigate(`/a/${accepted.analysis_id}`);
    } catch (e) {
      setServerError(message(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <UploadContext.Provider value={{ choose, add }}>
      {children}
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPTED_EXTENSIONS.join(",")}
        className="sr-only"
        tabIndex={-1}
        aria-hidden
        onChange={(e) => {
          if (e.target.files) add(e.target.files);
          e.target.value = "";
        }}
      />
      <AnimatePresence>{dragging && <DropOverlay />}</AnimatePresence>
      <AnimatePresence>
        {open && (
          <Panel
            files={files}
            busy={busy}
            serverError={serverError}
            onRemove={(name) => setFiles((current) => current.filter((f) => f.name !== name))}
            onMore={choose}
            onClose={close}
            onSubmit={submit}
          />
        )}
      </AnimatePresence>
    </UploadContext.Provider>
  );
}

function DropOverlay() {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.15 }}
      className="pointer-events-none fixed inset-0 z-[60] bg-brand/10 p-4 backdrop-blur-[3px] sm:p-7"
    >
      <motion.div
        initial={{ scale: 0.98 }}
        animate={{ scale: 1 }}
        transition={{ duration: 0.25, ease: EASE }}
        className="flex h-full flex-col items-center justify-center rounded-[28px] border-[3px] border-dashed border-brand bg-paper/80 px-6 text-center"
      >
        <motion.span
          animate={{ y: [0, -8, 0] }}
          transition={{ duration: 1.2, repeat: Infinity, ease: "easeInOut" }}
          className="text-brand"
        >
          <UploadIcon className="h-16 w-16" />
        </motion.span>
        <p className="mt-5 text-[clamp(24px,3vw,34px)] font-extrabold tracking-[-0.03em]">Drop your reports to compare them</p>
        <p className="mt-2 text-[16px] text-pencil">{LIMITS}</p>
      </motion.div>
    </motion.div>
  );
}

function Panel({
  files,
  busy,
  serverError,
  onRemove,
  onMore,
  onClose,
  onSubmit,
}: {
  files: File[];
  busy: boolean;
  serverError: string | null;
  onRemove: (name: string) => void;
  onMore: () => void;
  onClose: () => void;
  onSubmit: () => void;
}) {
  const problem = files.length ? checkUploads(files) : null;
  const ready = files.length > 0 && !problem;
  const submitRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  useEffect(() => {
    if (ready) submitRef.current?.focus();
  }, [ready]);

  const title = !files.length
    ? "Choose two to four reports"
    : ready
      ? `Ready to compare ${files.length} reports`
      : files.length === 1
        ? "Add at least one more report"
        : "Check these files";

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="fixed inset-0 z-[55] flex items-end justify-center bg-ink/35 backdrop-blur-[2px] sm:items-center sm:p-6"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-labelledby="upload-title"
        initial={{ opacity: 0, y: 24, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 16, scale: 0.98 }}
        transition={{ duration: 0.3, ease: EASE }}
        className="max-h-[90vh] w-full max-w-[560px] overflow-y-auto rounded-t-3xl bg-paper p-6 shadow-[0_40px_90px_-30px_rgba(16,20,24,0.5)] sm:rounded-3xl sm:p-7"
      >
        <div className="flex items-start justify-between gap-4">
          <h2 id="upload-title" className="text-[22px] font-extrabold tracking-[-0.02em]">
            {title}
          </h2>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="-mr-1 rounded-full p-1 text-faint transition hover:bg-wash hover:text-ink">
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" aria-hidden>
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </div>
        <p className="mt-1 text-[15px] leading-relaxed text-pencil">
          Six agents will read them; the verifier checks every clash before you see it.
        </p>

        <ul className="mt-4">
          <AnimatePresence initial={false}>
            {files.map((f) => {
              const kind = fileKind(f.name);
              return (
                <motion.li
                  key={f.name}
                  layout
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.25, ease: EASE }}
                  className="overflow-hidden"
                >
                  <div className="flex items-center gap-3 border-b border-rule py-3">
                    <span
                      className={cx(
                        "flex h-10 w-9 shrink-0 items-end justify-center rounded-md pb-1 text-[10px] font-extrabold",
                        kind === "PDF" ? "bg-clash/10 text-clash" : "bg-steel/10 text-steel",
                      )}
                    >
                      {kind}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[15px] font-bold">{f.name}</span>
                    <span className="shrink-0 text-[14px] text-pencil tabular-nums">{Math.max(1, Math.round(f.size / 1024))} KB</span>
                    <button
                      type="button"
                      onClick={() => onRemove(f.name)}
                      disabled={busy}
                      aria-label={`Remove ${f.name}`}
                      className="shrink-0 rounded-full p-1 text-faint transition hover:bg-wash hover:text-clash"
                    >
                      <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2.4} strokeLinecap="round" aria-hidden>
                        <path d="M6 6l12 12M18 6L6 18" />
                      </svg>
                    </button>
                  </div>
                </motion.li>
              );
            })}
          </AnimatePresence>
        </ul>

        {files.length < 4 && (
          <button type="button" onClick={onMore} disabled={busy} className="mt-3 text-[14px] font-semibold text-brand hover:underline">
            + {files.length ? "Add another file" : "Choose files"}
          </button>
        )}

        {(problem || serverError) && files.length > 0 && (
          <p className={cx("mt-3 text-[14px] font-semibold", serverError || files.length > 1 ? "text-clash" : "text-pencil")}>
            {serverError ?? problem}
          </p>
        )}

        <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button ref={submitRef} type="button" onClick={onSubmit} disabled={!ready || busy} className={cx(button.primary, "shrink-0 whitespace-nowrap")}>
            {busy ? "Uploading" : ready ? `Analyse ${files.length} reports` : "Analyse"}
          </button>
          <span className="text-[14px] text-pencil">Takes 1 to 7 minutes; you can watch each agent work.</span>
        </div>
      </motion.div>
    </motion.div>
  );
}
