import { useRoute } from "./hooks";
import { AnalysisPage } from "./pages/Analysis";
import { HomePage } from "./pages/Home";

export function App() {
  const route = useRoute();
  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-3">
          <a href="#/" className="flex items-center gap-2 font-semibold tracking-tight">
            <span className="grid h-7 w-7 place-items-center rounded-lg bg-indigo-600 text-sm text-white">C</span>
            ClashMap
          </a>
          <span className="hidden text-sm text-slate-500 sm:inline">Multi-source synthesis &amp; contradiction detection</span>
          <a href="#/" className="ml-auto text-sm font-medium text-indigo-600 hover:underline">
            New analysis
          </a>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        {route.page === "analysis" ? <AnalysisPage key={route.id} id={route.id} /> : <HomePage />}
      </main>
    </div>
  );
}
