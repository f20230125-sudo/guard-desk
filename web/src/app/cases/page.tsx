"use client";

import { useEffect, useMemo, useState } from "react";
import { CaseRow } from "@/components/CaseList";
import { Notice } from "@/components/ui";
import { api } from "@/lib/api";
import { useLive } from "@/lib/live";
import type { Case } from "@/lib/types";

const FILTERS = [
  { key: "open", label: "Open", match: (c: Case) => !["gone", "fixed", "not_affected", "pr_open"].includes(c.status) },
  { key: "affected", label: "Affected", match: (c: Case) => c.verdict?.status === "affected" },
  { key: "not", label: "Not affected", match: (c: Case) => c.verdict?.status === "not_affected" },
  { key: "all", label: "All", match: () => true },
];

export default function CasesPage() {
  const { events } = useLive();
  const [rows, setRows] = useState<Case[] | null>(null);
  const [filter, setFilter] = useState("open");
  const [error, setError] = useState<string | null>(null);
  const last = events.length ? events[events.length - 1].id : 0;

  useEffect(() => {
    api.cases().then(setRows).catch((e) => setError(String(e)));
  }, [last]);

  const shown = useMemo(() => (rows ?? []).filter(FILTERS.find((f) => f.key === filter)!.match), [rows, filter]);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">Cases</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">One advisory, one repository.</h1>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">
          A case opens when an installed version falls inside an advisory&apos;s affected range. Version matching stops there; Trace then checks
          whether the vulnerable code is actually used.
        </p>
      </div>
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter cases">
        {FILTERS.map((f) => (
          <button key={f.key} role="tab" aria-selected={filter === f.key} onClick={() => setFilter(f.key)} className={`rounded-full px-3 py-1.5 text-sm ${filter === f.key ? "bg-fg text-bg" : "border border-line-strong hover:bg-surface-2"}`}>
            {f.label} {rows ? `(${rows.filter(f.match).length})` : ""}
          </button>
        ))}
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <section className="panel overflow-hidden">
        {shown.length ? <ul>{shown.map((c) => <CaseRow key={c.id} c={c} />)}</ul> : <p className="px-5 py-4 text-sm text-muted">{rows ? "No cases here." : "Loading."}</p>}
      </section>
    </div>
  );
}
