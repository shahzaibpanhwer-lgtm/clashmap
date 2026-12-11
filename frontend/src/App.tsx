import { MotionConfig } from "motion/react";
import { UploadIcon, UploadProvider, useUpload } from "./components/UploadFlow";
import { cx } from "./components/ui";
import { useRoute } from "./hooks";
import { AnalysisPage } from "./pages/Analysis";
import { HomePage } from "./pages/Home";

/** The mark: two sources on an axis, one red arc between them. */
function Logo() {
  return (
    <svg viewBox="0 0 32 20" className="h-5 w-8" aria-hidden>
      <path d="M 5 16 C 5 2, 27 2, 27 16" fill="none" stroke="var(--color-clash)" strokeWidth="2.6" strokeLinecap="round" />
      <circle cx="5" cy="16" r="3" fill="var(--color-ink)" />
      <circle cx="27" cy="16" r="3" fill="var(--color-ink)" />
    </svg>
  );
}

/**
 * On the start page the header stays on screen so Upload is always one click
 * away; in the workspace it scrolls away, leaving the sidebar the room.
 */
function Header({ workspace }: { workspace: boolean }) {
  const { choose } = useUpload();
  const link = "text-[14px] font-semibold underline decoration-ink/25 underline-offset-4 hover:decoration-ink";
  return (
    <header className={cx("z-40 border-b border-rule", workspace ? "bg-paper" : "sticky top-0 bg-paper/85 backdrop-blur-md")}>
      <div className={cx("mx-auto flex items-center gap-3 px-4 py-3 sm:px-8", workspace ? "max-w-[1480px]" : "max-w-[1240px]")}>
        <a href="#/" className="flex items-center gap-2.5 text-[17px] font-extrabold tracking-[-0.02em]">
          <Logo />
          ClashMap
        </a>
        <span className="ml-auto flex items-center gap-4 sm:gap-5">
          {workspace ? (
            <a href="#/" className={link}>
              New analysis
            </a>
          ) : (
            <button
              type="button"
              className={link}
              onClick={() => document.getElementById("recent")?.scrollIntoView({ behavior: "smooth", block: "center" })}
            >
              Recent
            </button>
          )}
          <button type="button" onClick={choose} className="inline-flex items-center gap-1.5 rounded-full bg-brand px-4 py-2 text-[14px] font-semibold text-paper transition hover:bg-brand/85 active:scale-[0.98]">
            <UploadIcon className="h-4 w-4" />
            Upload
          </button>
        </span>
      </div>
    </header>
  );
}

export function App() {
  const route = useRoute();
  const workspace = route.page === "analysis";
  return (
    <MotionConfig reducedMotion="user">
      <UploadProvider>
        <div className={cx("min-h-screen overflow-x-clip", workspace && "bg-wash")}>
          <Header workspace={workspace} />
          <main className={cx("mx-auto px-4 sm:px-8", workspace ? "max-w-[1480px] py-6 sm:py-8" : "max-w-[1240px] py-10 sm:py-14")}>
            {route.page === "analysis" ? (
              <AnalysisPage key={route.id} id={route.id} view={route.view} item={route.item} />
            ) : (
              <HomePage />
            )}
          </main>
        </div>
      </UploadProvider>
    </MotionConfig>
  );
}
