import { MotionConfig } from "motion/react";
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

export function App() {
  const route = useRoute();
  const workspace = route.page === "analysis";
  return (
    <MotionConfig reducedMotion="user">
      <div className={cx("min-h-screen overflow-x-clip", workspace && "bg-wash")}>
        <header className="border-b border-rule bg-paper">
          <div className={cx("mx-auto flex items-center gap-3 px-4 py-4 sm:px-8", workspace ? "max-w-[1480px]" : "max-w-[1240px]")}>
            <a href="#/" className="flex items-center gap-2.5 text-[17px] font-extrabold tracking-[-0.02em]">
              <Logo />
              ClashMap
            </a>
            <a href="#/" className="ml-auto text-[14px] font-semibold underline decoration-ink/25 underline-offset-4 hover:decoration-ink">
              New analysis
            </a>
          </div>
        </header>
        <main className={cx("mx-auto px-4 sm:px-8", workspace ? "max-w-[1480px] py-6 sm:py-8" : "max-w-[1240px] py-10 sm:py-14")}>
          {route.page === "analysis" ? (
            <AnalysisPage key={route.id} id={route.id} view={route.view} item={route.item} />
          ) : (
            <HomePage />
          )}
        </main>
      </div>
    </MotionConfig>
  );
}
