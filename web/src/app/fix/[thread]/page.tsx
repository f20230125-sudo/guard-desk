"use client";

import { Check, Circle, Hourglass, Loader2, Minus } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Office } from "@/components/Office";
import type { Flight, RoomAgent } from "@/components/Room";
import { Notice } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { AGENT_ORDER, agentColor, agentName, clock } from "@/lib/format";
import { useNow } from "@/lib/live";
import { latestBubbles, plain } from "@/lib/plain";
import type { AgentId, DeskEvent, Recap } from "@/lib/types";

type StepState = "pending" | "active" | "done" | "waiting" | "skipped";

const STEPS: { agent: AgentId; text: string }[] = [
  { agent: "warden", text: "Warden reads the request and plans" },
  { agent: "scout", text: "Scout finds the repository's alerts" },
  { agent: "vera", text: "Vera checks which ones really matter" },
  { agent: "mend", text: "Mend finds safe upgrades" },
  { agent: "iris", text: "Iris writes it up for Uzair" },
];

export default function FixPage() {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading…</p>}>
      <Fix />
    </Suspense>
  );
}

function Fix() {
  const { thread } = useParams<{ thread: string }>();
  const params = useSearchParams();
  const repoParam = params.get("repo");
  const simulate = params.get("simulate") === "auto";
  const router = useRouter();
  const now = useNow(3000);
  const [events, setEvents] = useState<DeskEvent[]>([]);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [recap, setRecap] = useState<Recap | null>(null);
  const [flights, setFlights] = useState<Flight[]>([]);
  const after = useRef(0);
  const mountedAt = useRef<number | null>(null);

  // Start the fix once (a reload must not start it again).
  useEffect(() => {
    if (!repoParam && !simulate) return;
    const key = `fix-started-${thread}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch {
      /* private mode: start anyway */
    }
    const t = setTimeout(() => setStarting(true), 0);
    (repoParam ? api.fix(repoParam, thread) : api.tryAuto(thread))
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 409) {
          try {
            const body = JSON.parse(e.message) as { thread_id?: string; message?: string };
            if (body.thread_id && body.thread_id !== thread) {
              router.replace(`/fix/${body.thread_id}`);
              return;
            }
          } catch {
            /* fall through */
          }
        }
        setStartError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => setStarting(false));
    return () => clearTimeout(t);
  }, [repoParam, simulate, thread, router]);

  // Follow the thread's log.
  useEffect(() => {
    let stop = false;
    // a hidden tab, or one nobody has touched for a quarter of an hour, waits instead of reading the
    // database every two seconds; any key, click, scroll or mouse move wakes it on the next tick
    let lastInput = Date.now();
    const seen = () => {
      lastInput = Date.now();
    };
    const kinds = ["pointermove", "pointerdown", "keydown", "wheel", "touchstart", "scroll"] as const;
    kinds.forEach((k) => window.addEventListener(k, seen, { passive: true }));
    const tick = async () => {
      if (document.visibilityState !== "visible" || Date.now() - lastInput > 15 * 60 * 1000) {
        if (!stop) setTimeout(tick, 2000);
        return;
      }
      try {
        const rows = await api.events(after.current, { thread }, 300);
        if (stop) return;
        if (rows.length) {
          after.current = rows[rows.length - 1].id;
          if (mountedAt.current === null) mountedAt.current = rows[0].id;
          const fresh: Flight[] = [];
          for (const e of rows) {
            const to = e.kind === "handoff" && e.agent === "warden" ? e.text.match(/ to (\w+)\.$/)?.[1]?.toLowerCase() : undefined;
            if (to && to !== "warden" && AGENT_ORDER.includes(to as AgentId)) fresh.push({ id: e.id, to: to as AgentId });
          }
          setEvents((prev) => [...prev, ...rows]);
          if (fresh.length) {
            setFlights((f) => [...f, ...fresh].slice(-6));
            setTimeout(() => setFlights((f) => f.filter((x) => !fresh.some((n) => n.id === x.id))), 1700);
          }
        }
      } catch {
        /* try again on the next tick */
      }
      if (!stop) setTimeout(tick, 2000);
    };
    tick();
    return () => {
      stop = true;
      kinds.forEach((k) => window.removeEventListener(k, seen));
    };
  }, [thread]);

  const finished = events.find((e) => e.kind === "done" || e.kind === "failed");
  const lastApproval = [...events].reverse().find((e) => e.kind === "approval");
  const waitingForOwner = !finished && !!lastApproval?.text.startsWith("Waiting for you");

  useEffect(() => {
    if (finished || waitingForOwner) api.recap(1440, thread).then(setRecap).catch(() => {});
  }, [finished, waitingForOwner, thread]);

  const title =
    events.find((e) => e.run_title)?.run_title ?? (repoParam ? `Fix ${repoParam}` : simulate ? "Auto mode (simulated): fix the repository the team picks" : "A fix");
  const repo = title.match(/^(?:Auto mode(?: \(simulated\))?: )?[Ff]ix ([^:]+)/)?.[1] ?? repoParam ?? "the repository";
  const isAuto = title.startsWith("Auto mode");

  const lastBy = useMemo(() => {
    const out: Partial<Record<AgentId, DeskEvent>> = {};
    for (const e of events) out[e.agent as AgentId] = e;
    return out;
  }, [events]);

  const room = useMemo(() => {
    const bubbles = now && !finished ? latestBubbles(events, now, 120_000) : {};
    const out = {} as Record<AgentId, RoomAgent>;
    for (const a of AGENT_ORDER) {
      const last = lastBy[a];
      const recent = !!last && !!now && now - new Date(last.at).getTime() < 60_000;
      let state: RoomAgent["state"] = !finished && recent ? "working" : "idle";
      if (a === "iris" && waitingForOwner) state = "waiting";
      if (a === "warden" && !events.length && (starting || repoParam || simulate) && !startError) state = "working";
      const bubble = bubbles[a] ?? (a === "warden" && !events.length && !startError ? "Reading the request" : null);
      out[a] = { state, mood: finished ? "happy" : state === "working" ? "happy" : "normal", bubble: finished && a === "warden" ? "All done" : bubble };
    }
    return out;
  }, [events, lastBy, now, finished, waitingForOwner, starting, repoParam, simulate, startError]);

  const steps = STEPS.map((s, i): StepState => {
    const later = STEPS.slice(i + 1).some((n) => lastBy[n.agent]);
    const mine = !!lastBy[s.agent];
    if (s.agent === "iris" && waitingForOwner) return "waiting";
    if (finished) return mine ? "done" : "skipped";
    if (later) return mine ? "done" : "skipped";
    return mine || (i === 0 && (starting || events.length > 0)) ? "active" : "pending";
  });

  const log = useMemo(() => {
    const out: { id: number; at: string; agent: string; text: string }[] = [];
    for (const e of events) {
      if (e.kind === "model" || (e.kind === "tool" && e.agent !== "scout")) continue;
      const p = e.kind === "verdict" || e.kind === "done" || e.kind === "failed" ? e.text : plain(e);
      if (!p) continue;
      if (out.length && out[out.length - 1].text === p && out[out.length - 1].agent === e.agent) continue;
      out.push({ id: e.id, at: e.at, agent: e.agent, text: p });
    }
    return out.slice(-16);
  }, [events]);

  const handedOver = events.some((e) => e.text.includes("GitHub Actions worker"));
  const workerQuiet = handedOver && !finished && !!now && events.length > 0 && now - new Date(events[events.length - 1].at).getTime() > 25_000;

  return (
    <div className="flex flex-col gap-8">
      <div>
        <p className="eyebrow">
          <Link href="/live" className="hover:text-fg">
            Live
          </Link>{" "}
          / {isAuto ? "Auto mode" : "One-click fix"}
        </p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">
          Fixing <span className="font-mono">{repo}</span>
        </h1>
        <p className="mt-3 max-w-[70ch] text-sm leading-relaxed text-muted">
          All five agents are on it. Dry-run: nothing is written to GitHub, and anything that would be waits for Uzair&apos;s approval. You can leave
          this page and come back; the work carries on.
        </p>
      </div>

      {startError && <Notice tone="error">{startError}</Notice>}

      <section aria-label="Progress" className="panel p-5">
        <ol className="grid gap-3 sm:grid-cols-5">
          {STEPS.map((s, i) => {
            const st = steps[i];
            const Icon = st === "done" ? Check : st === "active" ? Loader2 : st === "waiting" ? Hourglass : st === "skipped" ? Minus : Circle;
            return (
              <li key={s.agent} className="flex items-start gap-2.5 text-sm">
                <Icon
                  size={16}
                  aria-hidden
                  className={`mt-0.5 shrink-0 ${st === "active" ? "animate-spin" : ""}`}
                  style={{ color: st === "pending" || st === "skipped" ? "var(--fg-faint)" : agentColor(s.agent) }}
                />
                <span>
                  <span className={st === "pending" || st === "skipped" ? "text-muted" : ""}>{s.text}</span>
                  <span className="block text-xs text-faint">
                    {{ pending: "Not yet", active: "Working", done: "Done", waiting: "Waiting for Uzair", skipped: "Not needed" }[st]}
                  </span>
                </span>
              </li>
            );
          })}
        </ol>
      </section>

      <section aria-label="The office" className="panel overflow-hidden">
        <div className="bg-sunken px-2 py-4 sm:px-6">
          <Office agents={room} flights={flights} label={`The team working on ${repo}`} />
        </div>
        {workerQuiet && (
          <p className="border-t border-line px-5 py-3 text-xs text-muted">
            The heavy work moved to the GitHub Actions worker. It takes up to a minute to start; the agents pick up where they left off.
          </p>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <section aria-labelledby="log" className="panel overflow-hidden">
          <h2 id="log" className="border-b border-line px-5 py-3 text-sm font-medium">
            Step by step
          </h2>
          {log.length ? (
            <ol className="divide-y divide-line">
              {log.map((l) => (
                <li key={l.id} className="flex items-start gap-3 px-5 py-2.5 text-sm">
                  <span aria-hidden className="mt-1.5 h-2 w-2 shrink-0 rounded-full" style={{ background: agentColor(l.agent) }} />
                  <span className="min-w-0 flex-1">
                    <span className="font-medium">{agentName(l.agent)}</span> <span className="text-muted">{l.text}</span>
                  </span>
                  <span className="shrink-0 font-mono text-xs text-faint">{clock(l.at)}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="px-5 py-4 text-sm text-muted">{startError ? "The fix did not start." : "Warden is reading the request (this first step takes about a minute)."}</p>
          )}
        </section>

        <section aria-labelledby="result" className="panel p-5">
          <h2 id="result" className="text-sm font-medium">
            {finished ? "The result" : waitingForOwner ? "Waiting for Uzair" : "When it is done"}
          </h2>
          {finished || waitingForOwner ? (
            <div className="mt-3 flex flex-col gap-4 text-sm">
              {finished && <p className="leading-relaxed">{finished.text}</p>}
              {finished && events.some((e) => e.kind === "error" && /out of quota or failing/.test(e.text)) && (
                <p className="rounded-lg border border-line-strong bg-surface-2 px-3 py-2 text-xs leading-relaxed text-muted">
                  Some alerts got no verdict because the free AI models were busy or at their daily limit. They reset every day at
                  12:00 Dubai time; a later run picks those alerts up again.
                </p>
              )}
              {waitingForOwner && (
                <p className="leading-relaxed text-muted">
                  Iris has written up what the team found and asked Uzair to approve it. Nothing is written until he says yes.
                </p>
              )}
              {recap && (
                <ul className="flex flex-col gap-3">
                  {AGENT_ORDER.filter((a) => !recap.agents[a].quiet).map((a) => (
                    <li key={a}>
                      <p className="font-medium" style={{ color: agentColor(a) }}>
                        {agentName(a)}
                      </p>
                      <ul className="mt-1 flex flex-col gap-1 text-muted">
                        {recap.agents[a].lines.map((l) => (
                          <li key={l}>{l}</li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-xs text-muted">
                Every step, with each tool and model call: <Link href={`/runs/${events[0]?.run_id ?? ""}`} className="underline underline-offset-4">the full run</Link>.
              </p>
            </div>
          ) : (
            <p className="mt-3 text-sm leading-relaxed text-muted">
              You will see what Vera concluded for each alert, what Mend would upgrade, and what Iris asks Uzair to approve. A typical fix takes three to
              six minutes on free models.
            </p>
          )}
        </section>
      </div>
    </div>
  );
}
