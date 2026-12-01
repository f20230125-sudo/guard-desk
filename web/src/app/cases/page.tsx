"use client";

import { Search } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { CaseRow } from "@/components/CaseList";
import { DECISIONS } from "@/components/Decision";
import { Button, Notice } from "@/components/ui";
import { api } from "@/lib/api";
import { useLive } from "@/lib/live";
import type { Case, Severity } from "@/lib/types";

const FILTERS = [
  { key: "open", label: "Open", match: (c: Case) => !["gone", "fixed", "not_affected", "pr_open"].includes(c.status) },
  { key: "affected", label: "Affected", match: (c: Case) => c.verdict?.status === "affected" },
  { key: "not", label: "Not affected", match: (c: Case) => c.verdict?.status === "not_affected" },
  { key: "all", label: "All", match: () => true },
];
const SEVERITIES: Severity[] = ["critical", "high", "moderate", "low"];
const PAGE = 40;

export default function CasesPage() {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading…</p>}>
      <Cases />
    </Suspense>
  );
}

function Cases() {
  const { events } = useLive();
  const repoParam = useSearchParams().get("repo") ?? "";
  const [rows, setRows] = useState<Case[] | null>(null);
  const [filter, setFilter] = useState("open");
  const [severity, setSeverity] = useState<Severity | null>(null);
  const [decision, setDecision] = useState<string | null>(null);
  const [q, setQ] = useState(repoParam);
  const [limit, setLimit] = useState(PAGE);
  const [error, setError] = useState<string | null>(null);
  const last = events.length ? events[events.length - 1].id : 0;

  // Refresh when the desk does something, at most every 30 seconds (the full list is large).
  const lastFetch = useRef(0);
  useEffect(() => {
    const wait = Math.max(0, 30000 - (Date.now() - lastFetch.current));
    const t = setTimeout(() => {
      lastFetch.current = Date.now();
      api.cases().then(setRows).catch((e) => setError(String(e)));
    }, wait);
    return () => clearTimeout(t);
  }, [last]);

  const byFilter = useMemo(() => (rows ?? []).filter(FILTERS.find((f) => f.key === filter)!.match), [rows, filter]);
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return byFilter.filter(
      (c) =>
        (!severity || c.severity === severity) &&
        (!decision || c.decision === decision) &&
        (!needle || [c.repo, c.package, c.advisory, c.summary ?? ""].some((v) => v.toLowerCase().includes(needle))),
    );
  }, [byFilter, severity, decision, q]);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">Cases</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">One advisory, one repository.</h1>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">
          A case opens when an installed version falls inside an advisory&apos;s affected range. Version matching stops there; Vera then checks
          whether the vulnerable code is actually used.
        </p>
      </div>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter cases">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              role="tab"
              aria-selected={filter === f.key}
              onClick={() => {
                setFilter(f.key);
                setLimit(PAGE);
              }}
              className={`rounded-full px-3 py-1.5 text-sm ${filter === f.key ? "bg-fg text-bg" : "border border-line-strong hover:bg-surface-2"}`}
            >
              {f.label} {rows ? `(${rows.filter(f.match).length})` : ""}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex min-w-[260px] flex-1 items-center gap-2 rounded-lg border border-line-strong px-3 py-2 sm:max-w-[420px]">
            <Search size={15} aria-hidden className="text-faint" />
            <span className="sr-only">Search cases</span>
            <input
              type="search"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setLimit(PAGE);
              }}
              placeholder="Repository, package or advisory"
              className="w-full bg-transparent text-sm outline-none"
            />
          </label>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Severity">
            {SEVERITIES.map((s) => (
              <button
                key={s}
                type="button"
                aria-pressed={severity === s}
                onClick={() => {
                  setSeverity((x) => (x === s ? null : s));
                  setLimit(PAGE);
                }}
                className={`rounded-full px-2.5 py-1 text-xs capitalize ${severity === s ? "bg-fg text-bg" : "border border-line hover:bg-surface-2"}`}
              >
                {s} {rows ? `(${byFilter.filter((c) => c.severity === s).length})` : ""}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="What to do">
            {DECISIONS.map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={decision === d}
                title={{ Act: "Fix now", Attend: "Fix sooner than usual", "Track*": "Watch closely", Track: "No action now" }[d]}
                onClick={() => {
                  setDecision((x) => (x === d ? null : d));
                  setLimit(PAGE);
                }}
                className={`rounded-full px-2.5 py-1 text-xs ${decision === d ? "bg-fg text-bg" : "border border-line hover:bg-surface-2"}`}
              >
                {d} {rows ? `(${byFilter.filter((c) => c.decision === d).length})` : ""}
              </button>
            ))}
          </div>
        </div>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <section className="panel overflow-hidden">
        {shown.length ? (
          <ul>
            {shown.slice(0, limit).map((c) => (
              <CaseRow key={c.id} c={c} />
            ))}
          </ul>
        ) : (
          <p className="px-5 py-4 text-sm text-muted">{rows ? "No cases match." : "Loading."}</p>
        )}
      </section>
      {shown.length > limit && (
        <div className="flex items-center justify-center gap-3 text-sm text-muted">
          <span>
            Showing {limit} of {shown.length}
          </span>
          <Button onClick={() => setLimit((n) => n + PAGE)}>Show {Math.min(PAGE, shown.length - limit)} more</Button>
        </div>
      )}
    </div>
  );
}
