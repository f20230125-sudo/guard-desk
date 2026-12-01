"use client";

import { Search, Volume2, Wrench, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { AutoMode } from "@/components/AutoMode";
import { Face } from "@/components/Face";
import { Office } from "@/components/Office";
import type { Flight, RoomAgent, Screen } from "@/components/Room";
import { Button, Notice, SeverityCounts } from "@/components/ui";
import { api } from "@/lib/api";
import { fixUrl } from "@/lib/fix";
import { AGENT_ORDER, agentColor, agentName, ago, clock } from "@/lib/format";
import { useLive, useNow } from "@/lib/live";
import { latestBubbles, plain } from "@/lib/plain";
import { useVoice } from "@/lib/voice";
import type { AgentId, Recap, Repo } from "@/lib/types";

const ROLE: Record<AgentId, string> = {
  warden: "Plans the work",
  scout: "Watches for alerts",
  vera: "Checks if they matter",
  mend: "Finds safe upgrades",
  iris: "Writes it up, asks Uzair",
};

/** A number that counts up to its value when it first appears (still for reduced motion). */
function CountUp({ value }: { value: number }) {
  const [shown, setShown] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    const a = from.current;
    let raf = 0;
    const tick = (t: number) => {
      const k = reduced ? 1 : Math.min(1, (t - start) / 900);
      const eased = 1 - Math.pow(1 - k, 3);
      setShown(Math.round(a + (value - a) * eased));
      if (k < 1) raf = requestAnimationFrame(tick);
      else from.current = value;
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value]);
  return <span className="tabular">{shown.toLocaleString("en-GB")}</span>;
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
  const [selected, setSelected] = useState<AgentId | null>(null);
  const voice = useVoice();
  const [repoCount, setRepoCount] = useState<number | null>(null);
  useEffect(() => {
    api
      .repos()
      .then((r) => setRepoCount(r.length))
      .catch(() => {});
  }, []);

  // The wall screen in the room shows the desk's own numbers.
  const screen: Screen | undefined = floor
    ? {
        title: `LIVE ${now ? new Date(now).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : ""}`,
        lines: [
          `${floor.posture.unchecked ?? floor.posture.open} to check`,
          `${floor.posture.by_severity.critical ?? 0} critical, ${floor.posture.by_severity.high ?? 0} high`,
          `${floor.posture.not_affected ?? 0} shown harmless`,
          busy ? `${busy} of 5 at work` : "all quiet",
        ],
      }
    : undefined;

  // The last few steps, said plainly, for the strip under the room.
  const ticker = useMemo(() => {
    const out: { id: number; at: string; agent: string; text: string }[] = [];
    for (let i = events.length - 1; i >= 0 && out.length < 4; i--) {
      const e = events[i];
      if (e.kind === "model" || e.kind === "tool") continue;
      const t = plain(e);
      if (t && !(out.length && out[out.length - 1].text === t)) out.push({ id: e.id, at: e.at, agent: e.agent, text: t });
    }
    return out;
  }, [events]);

  const tiles: { label: string; value: number | null; note: string }[] = [
    { label: "Repositories watched", value: repoCount, note: "checked every three hours" },
    { label: "Alerts still to check", value: floor ? (floor.posture.unchecked ?? floor.posture.open) : null, note: "version matches nobody has judged yet" },
    { label: "Shown harmless", value: floor ? (floor.posture.not_affected ?? 0) : null, note: "with the evidence cited" },
    { label: "Real problems", value: floor ? (floor.posture.confirmed ?? 0) : null, note: "the code really uses the risky part" },
    { label: "Waiting for Uzair", value: floor ? floor.approvals.length : null, note: "nothing is written without his yes" },
  ];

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

      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5" aria-label="The desk in numbers">
        {tiles.map((t, i) => (
          <li key={t.label} className="panel rise-in p-4" style={{ animationDelay: `${i * 70}ms` }}>
            <p className="text-xs text-muted">{t.label}</p>
            <p className="mt-1 font-display text-3xl font-bold tracking-tight">{t.value == null ? "…" : <CountUp value={t.value} />}</p>
            <p className="mt-1 text-[11px] leading-snug text-faint">{t.note}</p>
          </li>
        ))}
      </ul>

      <AutoMode />

      <section aria-label="The office" className="panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-3 text-sm">
          <span className="flex items-center gap-2 font-medium">
            <span className={`h-2 w-2 rounded-full ${busy ? "live-dot bg-live" : "bg-faint"}`} aria-hidden />
            {busy ? `${busy} of 5 at work` : "Everyone is between jobs"}
          </span>
          <span className="text-xs text-muted">Click an agent to see what they did; click the screen, the board, the shelf or the coffee machine<span className="hidden sm:inline">; drag to turn the room</span>.</span>
        </div>
        <div className="relative bg-sunken px-2 py-4 sm:px-6">
          <Office agents={room} flights={flights} screen={screen} selected={selected} onSelect={(a) => setSelected((s) => (s === a ? null : a))} />
          {selected && (
            <div className="sound-pop absolute bottom-4 left-4 right-4 mx-auto max-w-[560px] rounded-2xl border border-line-strong bg-surface p-4 shadow-xl sm:bottom-auto sm:left-6 sm:right-auto sm:top-6 sm:mx-0 sm:w-[min(460px,45%)]" role="dialog" aria-label={`What ${agentName(selected)} did`}>
              <div className="flex items-start gap-3">
                <Face mood={room[selected].mood} color={agentColor(selected)} size={44} talking={voice.speaking === selected} />
                <div className="min-w-0 flex-1">
                  <p className="font-display text-lg font-semibold leading-tight">{agentName(selected)}</p>
                  <p className="text-xs text-muted">
                    {ROLE[selected]} · {room[selected].state === "working" ? "working now" : room[selected].state === "waiting" ? "waiting for Uzair" : "between jobs"}
                  </p>
                  <ul className="mt-2 flex flex-col gap-1 text-sm leading-snug">
                    {(recap?.agents[selected]?.lines ?? ["Loading…"]).slice(0, 4).map((l) => (
                      <li key={l} className="flex gap-2">
                        <span aria-hidden className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: agentColor(selected) }} />
                        <span>{l}</span>
                      </li>
                    ))}
                  </ul>
                  <div className="mt-3 flex gap-2">
                    <Button onClick={() => voice.playOne(selected)}>
                      <Volume2 size={14} aria-hidden /> Hear {agentName(selected)}
                    </Button>
                  </div>
                </div>
                <button type="button" aria-label="Close" onClick={() => setSelected(null)} className="rounded-full p-1 text-faint hover:bg-surface-2 hover:text-fg">
                  <X size={16} />
                </button>
              </div>
            </div>
          )}
        </div>
        <div className="border-t border-line px-5 py-3" aria-live="polite">
          {ticker.length ? (
            <ol className="flex flex-col gap-1.5 text-sm sm:flex-row sm:flex-wrap sm:gap-x-6">
              {ticker.map((t, i) => (
                <li key={t.id} className={`flex items-center gap-2 ${i ? "text-muted" : ""}`}>
                  <span className="font-mono text-xs text-faint">{clock(t.at)}</span>
                  <span aria-hidden className="h-1.5 w-1.5 rounded-full" style={{ background: agentColor(t.agent) }} />
                  <span>
                    <span className="font-medium">{agentName(t.agent)}</span> {t.text.charAt(0).toLowerCase() + t.text.slice(1)}
                  </span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="text-sm text-muted">Quiet right now. The scheduled check runs every three hours, or start a fix below.</p>
          )}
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
  const { floor } = useLive();
  const busy = !!floor?.models?.busy;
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
        Pick one of my repositories and watch all five agents work on it: Warden plans, Scout finds the alerts, Vera checks which ones really matter,
        Mend finds safe upgrades and Iris writes it up. It runs in dry-run, so nothing is written to GitHub, and anything that would be waits for my
        approval. Visitors can start three a day (the models run on free quotas).
      </p>
      {busy && (
        <p className="mt-4 rounded-lg border border-line-strong bg-surface-2 px-4 py-3 text-sm leading-relaxed">
          The free AI models the desk runs on are busy or at their daily limit right now, so a fix started now may end without
          verdicts. They reset every day at 12:00 Dubai time (08:00 UTC).
        </p>
      )}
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
                  onClick={() => router.push(fixUrl(r.id))}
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
