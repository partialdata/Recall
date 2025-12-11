import RecallForm from "../components/RecallForm";

export default function Home() {
  return (
    <main className="space-y-8">
      <header className="space-y-3">
        <p className="text-sm uppercase tracking-[0.2em] text-slate-500">
          Food Recall Lookup
        </p>
        <h1 className="text-3xl font-semibold text-slate-900">
          Check a UPC with evidence and lot/best-by filters
        </h1>
        <p className="text-slate-600 max-w-2xl">
          Enter a UPC and optional lot/best-by details to see recall status,
          evidence snippets, and how the match was determined.
        </p>
      </header>
      <RecallForm />
    </main>
  );
}
