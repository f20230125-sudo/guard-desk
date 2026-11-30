"use client";

import { Search, Wrench } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Face } from "@/components/Face";
import { Room, type Flight, type RoomAgent } from "@/components/Room";
import { Button, Notice, SeverityCounts } from "@/components/ui";
import { api } from "@/lib/api";
import { AGENT_ORDER, agentColor, agentName, ago } from "@/lib/format";
import { useLive, useNow } from "@/lib/live";
import { latestBubbles } from "@/lib/plain";
import type { AgentId, Recap, Repo } from "@/lib/types";

const ROLE: Record<AgentId, string> = {
  warden: "Plans the work",
  scout: "Watches for alerts",
  trace: "Checks if they matter",
  mend: "Finds safe upgrades",
  herald: "Writes it up, asks Uzair",
};

function newThreadId(): string {
  const b = new Uint8Array(5);
  crypto.getRandomValues(b);
  return "th-" + Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

export default function LivePage() {
  const { floor, events } = useLive();
  const now = useNow(5000);
  const [recap, setRecap] = useState<Recap | null>(null);
  const [minutes, setMinutes] = useState(60);
  const [flights, setFlights] = useState<Flight[]>([]);
  const seen = useRef<number | null>(null);
  const lastId = events.length ? events[events.length - 1].id : 0;

  // The recap refreshes when something new happens (at most every 20 seconds).
  const lastFetch = useRef(0);
  useEffect(() => {
    const due = Date.now() - lastFetch.current > 20000;
    const t = setTimeout(
      () => {
        lastFetch.current = Date.now();
        api.recap(minutes).then(setRecap).catch(() => {});
      },
      due ? 0 : 20000,
    );
    return () => clearTimeout(t);
  }, [lastId, minutes]);

  // New handoffs send a paper across the room.
  useEffect(() => {
    if (seen.current === null) {
      seen.current = lastId;
      return;
    }
    const fresh = events.filter((e) => e.id > (seen.current ?? 0) && e.kind === "handoff" && e.agent === "warden");
    seen.current = lastId;
    const add: Flight[] = [];
    for (const e of fresh) {
      const to = e.text.match(/ to (\w+)\.$/)?.[1]?.toLowerCase();
      if (to && to !== "warden" && AGENT_ORDER.includes(to as AgentId)) add.push({ id: e.id, to: to as AgentId });
    }
    if (!add.length) return;
    const t0 = setTimeout(() => setFlights((f) => [...f, ...add].slice(-6)), 0);
    const t1 = setTimeout(() => setFlights((f) => f.filter((x) => !add.some((a) => a.id === x.id))), 1700);
    return () => {
      clearTimeout(t0);
      clearTimeout(t1);
    };
  }, [lastId, events]);

  const room = useMemo(() => {
    const bubbles = now ? latestBubbles(events, now) : {};
    const out = {} as Record<AgentId, RoomAgent>;
    for (const a of AGENT_ORDER) {
      const card = floor?.agents[a];
      const state = card?.status ?? "idle";
      let mood = state === "working" ? "happy" : "normal";
      if (a === "scout" && floor?.activity) mood = floor.activity.mood;
      if (a === "warden" && floor) mood = floor.posture.mood;
      out[a] = { state, mood, bubble: bubbles[a] ?? (state === "waiting" ? "Waiting for Uzair's yes" : null) };
    }
    return out;
  }, [floor, events, now]);

  const busy = AGENT_ORDER.filter((a) => room[a].state === "working").length;

  return (
    <div className="flex flex-col gap-10">
      <div>
        <p className="eyebrow">Live</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">The office, right now.</h1>
        <p className="mt-3 max-w-[70ch] text-sm leading-relaxed text-muted">
          Five agents look after the security of my GitHub repositories. This room shows them as they work: a bubble says what each one is doing, and a
          sheet of paper flies across when Warden hands out a task. Below, what each of them did in the last hour, in plain words. At the end, you can
          give them a repository to fix.
        </p>
      </div>

      <section aria-label="The office" className="panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-3 text-sm">
          <span className="font-medium">{busy ? `${busy} of 5 at work` : "Everyone is between jobs"}</span>
          <span className="text-xs text-muted">Bubbles show the last 90 seconds. Move the pointer to look around.</span>
        </div>
        <div className="bg-sunken px-2 py-4 sm:px-6">
          <Room agents={room} flights={flights} />
        </div>
      </section>

      <section aria-labelledby="hour">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="eyebrow">What each one did</p>
            <h2 id="hour" className="mt-1 font-display text-2xl font-bold tracking-tight">
              {minutes === 60 ? "In the last hour" : "In the last 24 hours"}
            </h2>
          </div>
          <div className="flex gap-1 rounded-full border border-line p-1 text-xs" role="group" aria-label="Time window">
            {[60, 1440].map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={minutes === m}
                onClick={() => setMinutes(m)}
                className={`rounded-full px-3 py-1 transition ${minutes === m ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}
              >
                {m === 60 ? "Last hour" : "Last 24 hours"}
              </button>
            ))}
          </div>
        </div>
        <p className="mt-2 text-sm text-muted">Written from the desk&apos;s own log, not by a model, so it can only say what really happened.</p>
        <ul className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {AGENT_ORDER.map((a) => {
            const r = recap?.agents[a];
            return (
              <li key={a} className="panel flex flex-col gap-3 p-5">
                <div className="flex items-center gap-3">
                  <Face mood={room[a].mood} color={agentColor(a)} size={44} talking={room[a].state === "working"} />
                  <div className="min-w-0">
                    <p className="font-display text-lg font-semibold leading-tight">{agentName(a)}</p>
                    <p className="text-xs text-muted">{ROLE[a]}</p>
                  </div>
                  <span className="ml-auto text-xs text-faint">{r?.last_at && now ? ago(r.last_at, now) : r ? "quiet" : ""}</span>
                </div>
                {r ? (
                  <ul className="flex flex-col gap-1.5 text-sm leading-relaxed">
                    {r.lines.map((l) => (
                      <li key={l} className={`flex gap-2 ${r.quiet ? "text-muted" : ""}`}>
                        <span aria-hidden className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: agentColor(a) }} />
                        <span>{l}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted">Loading…</p>
                )}
                {r && !r.quiet && (
                  <p className="mt-auto text-xs text-faint">
                    {r.steps} steps: {r.tool_calls} tool calls, {r.model_calls} model calls
                  </p>
                )}
              </li>
            );
          })}
        </ul>
        {recap && AGENT_ORDER.every((a) => recap.agents[a].quiet) && minutes === 60 && (
          <p className="mt-4 text-sm text-muted">
            A quiet hour.{" "}
            <button type="button" className="underline underline-offset-4 hover:text-fg" onClick={() => setMinutes(1440)}>
              See the last 24 hours
            </button>{" "}
            or start a fix below.
          </p>
        )}
      </section>

      <FixARepo />
    </div>
  );
}

function FixARepo() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [repos, setRepos] = useState<Repo[] | null>(null);
  const [q, setQ] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open && !repos) api.repos().then(setRepos).catch((e) => setError(String(e.message ?? e)));
  }, [open, repos]);

  const list = (repos ?? [])
    .filter((r) => (r.summary?.deps ?? 0) > 0 && r.id.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => Object.values(b.open_by_severity).reduce((x, y) => x + (y ?? 0), 0) - Object.values(a.open_by_severity).reduce((x, y) => x + (y ?? 0), 0));

  return (
    <section aria-labelledby="fix" className="panel p-6 sm:p-8">
      <p className="eyebrow">Try it</p>
      <h2 id="fix" className="mt-1 font-display text-2xl font-bold tracking-tight">
        Fix a repository with one click
      </h2>
      <p className="mt-2 max-w-[68ch] text-sm leading-relaxed text-muted">
        Pick one of my repositories and watch all five agents work on it: Warden plans, Scout finds the alerts, Trace checks which ones really matter,
        Mend finds safe upgrades and Herald writes it up. It runs in dry-run, so nothing is written to GitHub, and anything that would be waits for my
        approval. Visitors can start three a day (the models run on free quotas).
      </p>
      {!open ? (
        <Button variant="primary" className="mt-5" onClick={() => setOpen(true)}>
          <Wrench size={15} aria-hidden /> Fix a repo
        </Button>
      ) : (
        <div className="mt-5">
          <label htmlFor="repo-search" className="text-sm font-medium">
            Which repository?
          </label>
          <div className="mt-2 flex items-center gap-2 rounded-lg border border-line-strong px-3 py-2">
            <Search size={15} aria-hidden className="text-faint" />
            <input
              id="repo-search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Type to filter"
              className="w-full bg-transparent text-sm outline-none"
              autoFocus
            />
          </div>
          {error && <Notice tone="error">{error}</Notice>}
          <ul className="mt-3 grid max-h-[360px] gap-2 overflow-y-auto sm:grid-cols-2">
            {repos === null && !error && <li className="text-sm text-muted">Loading the repositories…</li>}
            {list.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => router.push(`/fix/${newThreadId()}?repo=${encodeURIComponent(r.id.split("/").pop() ?? r.id)}`)}
                  className="flex w-full items-center justify-between gap-3 rounded-lg border border-line px-3 py-2.5 text-left transition hover:border-line-strong hover:bg-surface-2"
                >
                  <span className="min-w-0">
                    <span className="block truncate font-mono text-sm">{r.id.split("/").pop()}</span>
                    <span className="text-xs text-muted">{r.summary?.deps ?? 0} dependencies</span>
                  </span>
                  <SeverityCounts counts={r.open_by_severity} empty="No open alerts" />
                </button>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-muted">
            Repositories without a dependency manifest are not listed. <Link href="/repos" className="underline underline-offset-4">All repositories</Link>
          </p>
        </div>
      )}
    </section>
  );
}
