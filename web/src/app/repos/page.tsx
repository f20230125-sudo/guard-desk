"use client";

import { ArrowUpRight, Wrench } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Notice, SeverityCounts } from "@/components/ui";
import { api } from "@/lib/api";
import { fixUrl } from "@/lib/fix";
import { ago, plural, shortRepo } from "@/lib/format";
import { useNow } from "@/lib/live";
import type { Repo } from "@/lib/types";

const openCount = (r: Repo) => Object.values(r.open_by_severity).reduce((s, n) => s + (n ?? 0), 0);

export default function ReposPage() {
  const now = useNow();
  const router = useRouter();
  const [rows, setRows] = useState<Repo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.repos().then(setRows).catch((e) => setError(String(e)));
  }, []);
  const withDeps = (rows ?? []).filter((r) => (r.summary?.deps ?? 0) > 0).sort((a, b) => openCount(b) - openCount(a) || b.cases - a.cases);
  const without = (rows ?? []).filter((r) => (r.summary?.deps ?? 0) === 0);
  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">Repositories</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">What each one depends on.</h1>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">
          Every repository Scout has read: its manifests, how many dependencies they resolve to, and the cases still open. Pick one and the whole team
          will work on it.
        </p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {withDeps.map((r, i) => {
          const open = openCount(r);
          const name = shortRepo(r.id);
          return (
            <section key={r.id} className="panel rise-in flex min-w-0 flex-col p-5" style={{ animationDelay: `${Math.min(i, 12) * 35}ms` }}>
              <div className="flex items-baseline justify-between gap-3">
                <a href={`https://github.com/${r.id}`} target="_blank" rel="noopener noreferrer" className="flex min-w-0 items-center gap-1 font-mono text-sm font-medium hover:underline">
                  <span className="truncate">{name}</span>
                  <ArrowUpRight size={13} aria-hidden className="shrink-0 text-faint" />
                  <span className="sr-only">(opens GitHub)</span>
                </a>
                <span className="tabular shrink-0 text-xs text-faint">{plural(r.cases, "case")}</span>
              </div>
              <p className="mt-2 text-sm text-muted">
                {plural(r.summary?.deps ?? 0, "dependency", "dependencies")} in {plural(r.summary?.manifests?.length ?? 0, "manifest")}.
              </p>
              <div className="mt-3">
                <SeverityCounts counts={r.open_by_severity} empty={r.cases ? "Nothing open" : "No advisories"} />
              </div>
              {r.not_affected > 0 && <p className="mt-2 text-xs text-muted">{plural(r.not_affected, "case")} shown not to affect it.</p>}
              <div className="mt-auto flex items-center justify-between gap-2 pt-4">
                <p className="text-xs text-faint">Checked {now !== null ? ago(r.checked_at, now) : ""}</p>
                {open > 0 && (
                  <div className="flex gap-1.5">
                    <Link href={`/cases?repo=${encodeURIComponent(name)}`} className="rounded-full border border-line px-2.5 py-1 text-xs hover:bg-surface-2">
                      Cases
                    </Link>
                    <a
                      href={`/api/vex?repo=${encodeURIComponent(r.id)}&download=1`}
                      download={`${name}.openvex.json`}
                      title="Every verdict for this repository as an OpenVEX document"
                      className="rounded-full border border-line px-2.5 py-1 text-xs hover:bg-surface-2"
                    >
                      VEX
                    </a>
                    <button
                      type="button"
                      onClick={() => router.push(fixUrl(r.id))}
                      className="flex items-center gap-1 rounded-full bg-fg px-2.5 py-1 text-xs font-medium text-bg hover:opacity-90"
                      aria-label={`Fix ${name}: start the team on it`}
                    >
                      <Wrench size={12} aria-hidden /> Fix
                    </button>
                  </div>
                )}
              </div>
            </section>
          );
        })}
        {rows && !rows.length && <p className="text-sm text-muted">No repository has been checked yet.</p>}
      </div>
      {without.length > 0 && (
        <p className="text-sm text-muted">
          Also watched, with no dependency manifest to check: {without.map((r) => shortRepo(r.id)).join(", ")}.
        </p>
      )}
    </div>
  );
}
