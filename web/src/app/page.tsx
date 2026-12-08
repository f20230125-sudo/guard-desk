"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { AgentCard } from "@/components/AgentCard";
import { CaseRow } from "@/components/CaseList";
import { Feed } from "@/components/Feed";
import { GoalBox } from "@/components/GoalBox";
import { MeetTheTeam } from "@/components/MeetTheTeam";
import { Pending } from "@/components/Pending";
import { Notice, ScoreMeter, SeverityCounts, StatRow, Tag } from "@/components/ui";
import { api } from "@/lib/api";
import { AGENT_ORDER, ago, plural } from "@/lib/format";
import { useLive, useNow } from "@/lib/live";
import type { Case } from "@/lib/types";

function scoutNote(a?: { days: number | null; repo: string | null; annoyed_after_days: number }): string | undefined {
  if (!a || a.days == null) return undefined;
  const where = a.repo ? ` (${a.repo.split("/").pop()})` : "";
  if (a.days > a.annoyed_after_days) return `Annoyed: Uzair has not pushed anything for ${a.days} days. Nothing new to watch.`;
  return a.days === 0 ? `Happy: Uzair pushed code today${where}.` : `Happy: last push ${a.days} day${a.days === 1 ? "" : "s"} ago${where}.`;
}

const OPEN_STATUSES = "open,queued,analysing,analysed,fixing,fixed_pending_review,awaiting_approval,blocked";

export default function FloorPage() {
  const { floor, events, status } = useLive();
  const now = useNow();
  const [cases, setCases] = useState<Case[]>([]);
  const lastEvent = events.length ? events[events.length - 1].id : 0;

  // The eight most urgent open cases, read again when something happens (at most every 20 seconds);
  // the total comes from the floor's posture, which counts the same statuses.
  const lastFetch = useRef(0);
  useEffect(() => {
    const due = Date.now() - lastFetch.current > 20000;
    const t = setTimeout(
      () => {
        lastFetch.current = Date.now();
        api.cases(OPEN_STATUSES, 8).then(setCases).catch(() => {});
      },
      due ? 0 : 20000,
    );
    return () => clearTimeout(t);
  }, [lastEvent]);
  const openTotal = floor?.posture.open ?? cases.length;

  const mood = floor?.posture.mood ?? "normal";
  const working = floor ? Object.values(floor.agents).filter((a) => a.status === "working").length : 0;

  return (
    <div className="flex flex-col gap-8">
      <div>
        <p className="eyebrow">The floor</p>
        <div className="mt-2 flex flex-wrap items-end justify-between gap-4">
          <h1 className="font-display text-4xl font-bold tracking-tight sm:text-5xl">Every advisory, followed through.</h1>
          <div className="flex flex-wrap gap-2">
            {floor?.config.dry_run && <Tag>Dry-run: nothing is written to GitHub</Tag>}
            <Tag>{floor?.config.github_token ? "GitHub: token set" : "GitHub: public data only"}</Tag>
            <Tag>Writes need approval</Tag>
          </div>
        </div>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">
          Scout watches the advisory databases for every dependency of my repositories. Vera decides whether a repository is really affected, with
          evidence. Mend picks and tests the smallest safe upgrade. Iris writes the pull request. Warden plans the work and asks me before anything
          leaves the desk.
          {floor?.last_sweep && now !== null && <> Last check {ago(floor.last_sweep.started_at, now)}.</>}
        </p>
      </div>

      <MeetTheTeam />

      {status === "offline" && <Notice tone="error">The desk&apos;s API is not answering. The page tries again every few seconds.</Notice>}

      <div className="grid gap-6 lg:grid-cols-[300px_minmax(0,1fr)_300px]">
        <div className="side-col flex min-w-0 flex-col gap-4">
          {AGENT_ORDER.map((id) => (
            <AgentCard
              key={id}
              id={id}
              data={floor?.agents[id]}
              mood={id === "warden" ? mood : id === "scout" ? (floor?.activity?.mood ?? "normal") : floor?.agents[id]?.status === "working" ? "happy" : "normal"}
              note={id === "scout" ? scoutNote(floor?.activity) : undefined}
              compact
            />
          ))}
          <section className="panel p-5" aria-label="Today">
            <div className="flex items-baseline justify-between">
              <h2 className="eyebrow">Today</h2>
              <span className="text-xs text-faint">{working ? `${working} working` : "quiet"}</span>
            </div>
            <dl className="mt-2 divide-y divide-line">
              <StatRow label="Runs" value={floor?.today.runs ?? 0} />
              <StatRow label="Model calls" value={floor?.today.model_calls ?? 0} note={floor?.today.cached_calls ? `${floor.today.cached_calls} replayed` : undefined} />
              <StatRow label="Tool calls" value={floor?.today.tool_calls ?? 0} />
              <StatRow label="Advisory lookups" value={floor?.today.advisory_lookups ?? 0} />
              <StatRow label="GitHub requests" value={floor?.today.github_requests ?? 0} />
            </dl>
          </section>
        </div>

        <div className="flex min-w-0 flex-col gap-4">
          <GoalBox owner={floor?.owner ?? false} />
          <Pending approvals={floor?.approvals ?? []} owner={floor?.owner ?? false} />
          <Feed events={events} limit={3} steps={8} />
          <p className="text-center text-xs text-faint">The three latest runs; each run&apos;s page has every step.</p>
        </div>

        <div className="side-col flex min-w-0 flex-col gap-4">
          <section className="panel p-5" aria-label="Posture">
            <h2 className="eyebrow">Posture</h2>
            <p className="mt-2 flex items-baseline gap-2">
              <span className="tabular font-display text-5xl font-bold">{floor?.posture.score ?? "-"}</span>
              <span className="text-sm text-muted">of 100</span>
            </p>
            <div className="mt-3">
              <ScoreMeter score={floor?.posture.score ?? null} />
            </div>
            <p className="mt-3 text-xs leading-relaxed text-muted">
              Open cases that are not shown to be harmless, weighted by severity. Warden&apos;s face follows it.
            </p>
            <div className="mt-2">
              <SeverityCounts counts={floor?.posture.by_severity ?? {}} />
            </div>
            {floor?.kev && (
              <p className="mt-3 border-t border-line pt-3 text-xs leading-relaxed text-muted">
                {floor.kev.matched ? (
                  <>
                    <Link href="/cases" className="font-semibold text-fg underline underline-offset-4">
                      {plural(floor.kev.matched, "advisory", "advisories")} known to be exploited in the wild
                    </Link>{" "}
                    (CISA&apos;s list); they come first.
                  </>
                ) : (
                  <>None of the {floor.kev.advisories} advisories is on CISA&apos;s list of vulnerabilities exploited in the wild</>
                )}{" "}
                {now != null && <>· checked {ago(floor.kev.checked_at, now)}</>}.
              </p>
            )}
          </section>
          <section className="panel overflow-hidden" aria-label="Open cases">
            <div className="flex items-baseline justify-between px-5 pt-4">
              <h2 className="eyebrow">Open cases</h2>
              <Link href="/cases" className="text-xs text-muted underline underline-offset-4 hover:text-fg">
                All
              </Link>
            </div>
            {cases.length ? (
              <ul className="mt-2">{cases.slice(0, 8).map((c) => <CaseRow key={c.id} c={c} compact />)}</ul>
            ) : (
              <p className="px-5 pb-4 pt-2 text-sm text-muted">No open cases. {floor ? "" : "Loading."}</p>
            )}
            {openTotal > 8 && <p className="border-t border-line px-5 py-2 text-xs text-faint">{plural(openTotal - 8, "more case")} on the Cases page.</p>}
          </section>
        </div>
      </div>
    </div>
  );
}
