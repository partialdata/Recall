"use client";

import { useState } from "react";
import useSWRMutation from "swr/mutation";
import {
  LookupRequest,
  LookupResponse,
  RecallMatch,
  QARequest,
  QAResponse,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

async function lookupFetcher(
  url: string,
  { arg }: { arg: LookupRequest }
): Promise<LookupResponse> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(arg),
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(
      `Request failed: ${response.status} ${
        text ? `- ${text.slice(0, 200)}` : ""
      }`
    );
  }
  return response.json();
}

async function qaFetcher(
  url: string,
  { arg }: { arg: QARequest }
): Promise<QAResponse[]> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(arg),
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(
      `Request failed: ${response.status} ${
        text ? `- ${text.slice(0, 200)}` : ""
      }`
    );
  }
  return response.json();
}

function EvidenceList({ evidence }: { evidence: RecallMatch["evidence"] }) {
  if (!evidence || evidence.length === 0) {
    return null;
  }
  return (
    <div className="mt-3 space-y-2">
      <p className="text-xs font-semibold text-slate-600">Evidence</p>
      <div className="space-y-2">
        {evidence.map((item, idx) => (
          <div
            key={idx}
            className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
          >
            <div className="text-xs font-semibold text-slate-700">
              {item.label || "Note"}
            </div>
            <div className="text-sm text-slate-800">{item.text}</div>
            {item.url && (
              <a
                className="text-xs text-accent hover:underline"
                href={item.url}
                target="_blank"
                rel="noreferrer"
              >
                {item.location || "Source"}
              </a>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function RecallCard({ match }: { match: RecallMatch }) {
  return (
    <div className="card p-4 space-y-2">
      <div className="flex items-center justify-between">
        <div className="text-sm uppercase tracking-wide text-slate-500">
          {match.source}
        </div>
        <div className="text-xs rounded-full bg-slate-100 px-3 py-1 text-slate-700">
          {match.match_type} • score {match.score}
        </div>
      </div>
      <div>
        <h3 className="text-lg font-semibold text-slate-900">
          {match.title || match.product}
        </h3>
        <p className="text-sm text-slate-600">{match.brand}</p>
        {match.recall_date && (
          <p className="text-xs text-slate-500">Recall date: {match.recall_date}</p>
        )}
      </div>
      {match.reason && <p className="text-sm text-slate-800">{match.reason}</p>}
      {match.actions && (
        <p className="text-sm font-medium text-slate-900">
          Action: <span className="font-normal text-slate-700">{match.actions}</span>
        </p>
      )}
      <div className="flex flex-wrap gap-2 text-xs text-slate-600">
        {match.lot_codes?.length > 0 && (
          <span className="rounded-full bg-slate-100 px-3 py-1">
            Lots: {match.lot_codes.join(", ")}
          </span>
        )}
        {match.best_by_dates?.length > 0 && (
          <span className="rounded-full bg-slate-100 px-3 py-1">
            Best-by: {match.best_by_dates.join(", ")}
          </span>
        )}
        {match.matched_fields?.length > 0 && (
          <span className="rounded-full bg-slate-100 px-3 py-1">
            Matched: {match.matched_fields.join(", ")}
          </span>
        )}
      </div>
      {match.explanation && (
        <p className="text-xs text-slate-600">
          Why: <span className="text-slate-800">{match.explanation}</span>
        </p>
      )}
      <EvidenceList evidence={match.evidence} />
      {match.url && (
        <a
          className="text-sm text-accent hover:underline"
          href={match.url}
          target="_blank"
          rel="noreferrer"
        >
          Official notice
        </a>
      )}
    </div>
  );
}

function Results({ data }: { data: LookupResponse | undefined }) {
  if (!data) return null;
  if (data.matches.length === 0) {
    return (
      <div className="card p-4">
        <p className="text-sm text-slate-800">{data.message}</p>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <div className="text-sm text-slate-700">{data.message}</div>
      <div className="grid gap-3 md:grid-cols-2">
        {data.matches.map((m) => (
          <RecallCard key={m.recall_id} match={m} />
        ))}
      </div>
    </div>
  );
}

export default function RecallForm() {
  const [form, setForm] = useState<LookupRequest>({
    upc: "",
    product_hint: "",
    lot_code: "",
    best_by_date: "",
  });
  const [clientError, setClientError] = useState<string | null>(null);
  const [question, setQuestion] = useState<string>("");

  const { trigger, data, error, isMutating } = useSWRMutation<
    LookupResponse,
    Error,
    string,
    LookupRequest
  >(`${API_BASE}/lookup`, lookupFetcher);

  const {
    trigger: ask,
    data: qaData,
    error: qaError,
    isMutating: asking,
  } = useSWRMutation<QAResponse[], Error, string, QARequest>(
    `${API_BASE}/qa`,
    qaFetcher
  );

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.upc && !form.product_hint && !form.lot_code && !form.best_by_date) {
      setClientError("Enter at least one of: UPC, product hint, lot code, or best-by date.");
      return;
    }
    setClientError(null);
    await trigger(form);
  };

  const onAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) {
      setClientError("Enter a question for recall Q&A.");
      return;
    }
    if (!form.upc && !form.product_hint && !form.lot_code && !form.best_by_date) {
      setClientError("Provide context (UPC, product hint, lot, or best-by) before asking.");
      return;
    }
    setClientError(null);
    await ask({
      question,
      ...form,
    });
  };

  return (
    <div className="card p-6 space-y-6">
      <form className="space-y-4" onSubmit={onSubmit}>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="space-y-1">
            <span className="text-sm font-medium text-slate-800">UPC</span>
            <input
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900 shadow-sm focus:border-accent focus:outline-none"
              value={form.upc}
              onChange={(e) => setForm({ ...form, upc: e.target.value })}
              placeholder="e.g. 012345678905"
            />
          </label>
          <label className="space-y-1">
            <span className="text-sm font-medium text-slate-800">
              Product hint (optional)
            </span>
            <input
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900 shadow-sm focus:border-accent focus:outline-none"
              value={form.product_hint}
              onChange={(e) => setForm({ ...form, product_hint: e.target.value })}
              placeholder="Brand/product keywords"
            />
          </label>
          <label className="space-y-1">
            <span className="text-sm font-medium text-slate-800">Lot code (optional)</span>
            <input
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900 shadow-sm focus:border-accent focus:outline-none"
              value={form.lot_code}
              onChange={(e) => setForm({ ...form, lot_code: e.target.value })}
              placeholder="e.g. L2406S"
            />
          </label>
          <label className="space-y-1">
            <span className="text-sm font-medium text-slate-800">Best-by date (optional)</span>
            <input
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900 shadow-sm focus:border-accent focus:outline-none"
              value={form.best_by_date}
              onChange={(e) => setForm({ ...form, best_by_date: e.target.value })}
              placeholder="YYYY-MM-DD"
            />
          </label>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="submit"
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white shadow hover:bg-slate-900 disabled:opacity-60"
            disabled={isMutating}
          >
            {isMutating ? "Searching..." : "Search"}
          </button>
          {clientError && <span className="text-sm text-red-600">{clientError}</span>}
          {error && (
            <span className="text-sm text-red-600">
              Error: {error.message}. Check API URL ({API_BASE}/lookup) and server status.
            </span>
          )}
        </div>
      </form>
      <Results data={data} />
      <div className="space-y-3">
        <form className="space-y-3" onSubmit={onAsk}>
          <label className="space-y-1 block">
            <span className="text-sm font-medium text-slate-800">
              Ask a question about the recall (e.g., lots, regions, actions)
            </span>
            <textarea
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900 shadow-sm focus:border-accent focus:outline-none"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. What lots are affected?"
              rows={3}
            />
          </label>
          <div className="flex items-center gap-3">
            <button
              type="submit"
              className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white shadow hover:bg-sky-500 disabled:opacity-60"
              disabled={asking}
            >
              {asking ? "Asking..." : "Ask"}
            </button>
            {clientError && <span className="text-sm text-red-600">{clientError}</span>}
            {qaError && (
              <span className="text-sm text-red-600">
                Q&A error: {qaError.message}. Verify API is running at {API_BASE}/qa
              </span>
            )}
          </div>
        </form>
        {qaData && qaData.length > 0 && (
          <div className="space-y-3">
            <p className="text-sm font-semibold text-slate-800">Q&A results</p>
            <div className="space-y-3">
              {qaData.map((qa) => (
                <div key={qa.recall_id} className="card p-4 space-y-2">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-sm font-semibold text-slate-900">
                        {qa.recall_title || qa.recall_id}
                      </p>
                      <p className="text-xs text-slate-600">{qa.recall_id}</p>
                    </div>
                  </div>
                  <div className="space-y-2">
                    {qa.chunks.map((chunk, idx) => (
                      <div
                        key={idx}
                        className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
                      >
                        <div className="text-xs text-slate-500">Score: {chunk.score}</div>
                        <div className="text-sm text-slate-800">{chunk.text}</div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
