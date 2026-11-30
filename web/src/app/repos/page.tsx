"use client";

import { useEffect, useState } from "react";
import { Notice, SeverityCounts } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, plural, shortRepo } from "@/lib/format";
import { useNow } from "@/lib/live";
import type { Repo } from "@/lib/types";

export default function ReposPage() {
  const now = useNow();
  const [rows, setRows] = useState<Repo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.repos().then(setRows).catch((e) => setError(String(e)));
  }, []);
  const sorted = [...(rows ?? [])].sort((a, b) => Object.values(b.open_by_severity).reduce((s, n) => s + (n ?? 0), 0) - Object.values(a.open_by_severity).reduce((s, n) => s + (n ?? 0), 0));
  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">Repositories</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">What each one depends on.</h1>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">Every repository Scout has read: its manifests, how many dependencies they resolve to, and the cases still open.</p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {sorted.map((r) => (
          <section key={r.id} className="panel p-5">
            <div className="flex items-baseline justify-between gap-3">
              <a href={`https://github.com/${r.id}`} target="_blank" rel="noopener noreferrer" className="truncate font-mono text-sm font-medium hover:underline">{shortRepo(r.id)}</a>
              <span className="tabular text-xs text-faint">{plural(r.cases, "case")}</span>
            </div>
            <p className="mt-2 text-sm text-muted">
              {r.summary?.deps ?? 0} dependencies in {plural(r.summary?.manifests?.length ?? 0, "manifest")}.
            </p>
            <div className="mt-3">
              <SeverityCounts counts={r.open_by_severity} empty={r.cases ? "Nothing open" : "No advisories"} />
            </div>
            {r.not_affected > 0 && <p className="mt-2 text-xs text-muted">{plural(r.not_affected, "case")} shown not to affect it.</p>}
            <p className="mt-3 text-xs text-faint">Checked {now !== null ? ago(r.checked_at, now) : ""}</p>
          </section>
        ))}
        {rows && !rows.length && <p className="text-sm text-muted">No repository has been checked yet.</p>}
      </div>
    </div>
  );
}
