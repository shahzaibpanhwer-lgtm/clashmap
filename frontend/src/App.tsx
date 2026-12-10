import { MotionConfig } from "motion/react";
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
  return (
    <MotionConfig reducedMotion="user">
      <div className="min-h-screen">
        <header className="border-b border-rule">
          <div className="mx-auto flex max-w-[1240px] items-center gap-3 px-4 py-4 sm:px-8">
            <a href="#/" className="flex items-center gap-2.5 text-[17px] font-extrabold tracking-[-0.02em]">
              <Logo />
              ClashMap
            </a>
            <a href="#/" className="ml-auto text-[14px] font-semibold underline decoration-ink/25 underline-offset-4 hover:decoration-ink">
              New analysis
            </a>
          </div>
        </header>
        <main className="mx-auto max-w-[1240px] px-4 py-10 sm:px-8 sm:py-14">
          {route.page === "analysis" ? <AnalysisPage key={route.id} id={route.id} /> : <HomePage />}
        </main>
      </div>
    </MotionConfig>
  );
}
