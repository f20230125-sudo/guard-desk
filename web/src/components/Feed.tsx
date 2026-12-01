"use client";

import { AlertTriangle, ArrowRightLeft, Bot, Check, ChevronRight, CircleCheck, FileSearch, ListTodo, MessageSquare, Play, RotateCcw, ShieldCheck, Wrench, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { agentColor, agentName, clock, statusColor } from "@/lib/format";
import type { DeskEvent } from "@/lib/types";
import { Tag } from "./ui";

const ICONS: Record<string, LucideIcon> = {
  start: Play,
  say: MessageSquare,
  tool: Wrench,
  model: Bot,
  plan: ListTodo,
  handoff: ArrowRightLeft,
  verdict: FileSearch,
  submit: Check,
  reflect: RotateCcw,
  approval: ShieldCheck,
  error: AlertTriangle,
  done: CircleCheck,
  failed: AlertTriangle,
};

/** Lines the Floor shows. Model calls and raw tool lines are on the run's own page. */
const FLOOR_KINDS = new Set(["start", "say", "plan", "handoff", "verdict", "reflect", "approval", "error", "done", "failed"]);

export type RunGroup = { run: string; first: DeskEvent; events: DeskEvent[]; counts: Record<string, number> };

export function groupRuns(events: DeskEvent[]): RunGroup[] {
  const groups = new Map<string, RunGroup>();
  for (const e of events) {
    let g = groups.get(e.run_id);
    if (!g) {
      g = { run: e.run_id, first: e, events: [], counts: {} };
      groups.set(e.run_id, g);
    }
    g.events.push(e);
    g.counts[e.kind] = (g.counts[e.kind] ?? 0) + 1;
  }
  return [...groups.values()].sort((a, b) => b.events[b.events.length - 1].id - a.events[a.events.length - 1].id);
}

function markColor(e: DeskEvent): string | undefined {
  if (e.kind === "error" || e.kind === "failed") return statusColor("critical");
  if (e.kind === "verdict") return (e.data?.verdict as { status?: string })?.status === "affected" ? statusColor("serious") : statusColor("good");
  if (e.kind === "approval") return statusColor("warning");
  if (e.kind === "done") return statusColor("good");
  if (e.data && (e.data as { fault?: boolean }).fault) return statusColor("critical");
  return undefined;
}

/** Model answers can arrive as Markdown; the log shows them as plain sentences. */
export function tidy(text: string): string {
  return text
    .replace(/\s*\{'error':[^;]*/g, "")
    .replace(/^#{1,6}\s*/gm, "")
    .replace(/\s#{2,6}\s/g, " ")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/\s[-*]\s+(?=\*\*)/g, " ")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

const LONG = 280;

export function EventRow({ e, offset }: { e: DeskEvent; offset?: string }) {
  const [open, setOpen] = useState(false);
  const [full, setFull] = useState(false);
  // the line already starts with the agent's name, which is shown beside it: say it once
  const who = agentName(e.agent);
  const raw = tidy(e.text);
  const text = raw.startsWith(who + " ") ? raw.slice(who.length + 1).replace(/^./, (c) => c.toUpperCase()) : raw;
  const long = text.length > LONG;
  const Icon = ICONS[e.kind] ?? ChevronRight;
  const hasData = e.data && Object.keys(e.data).length > 0;
  return (
    <li className="border-t border-line first:border-t-0">
      <div className="flex items-start gap-3 px-5 py-3">
        <Icon size={15} className="mt-0.5 shrink-0" style={{ color: markColor(e) ?? "var(--fg-faint)" }} aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="text-sm leading-relaxed">
            <span className="mr-2 inline-flex items-center gap-1.5 text-xs font-medium" style={{ color: agentColor(e.agent) }}>
              {agentName(e.agent)}
            </span>
            <span className={e.kind === "say" || e.kind === "verdict" ? "text-fg" : "text-muted"}>{long && !full ? text.slice(0, text.lastIndexOf(" ", LONG) > 200 ? text.lastIndexOf(" ", LONG) : LONG) + "…" : text}</span>
            {(e.data as { dry_run?: boolean })?.dry_run && <span className="ml-2"><Tag>Rehearsal</Tag></span>}
            {(e.data as { fault?: boolean })?.fault && <span className="ml-2"><Tag>Fault injected</Tag></span>}
          </p>
          {long && (
            <button type="button" onClick={() => setFull((f) => !f)} className="mr-3 mt-1 text-xs text-faint underline underline-offset-4 hover:text-fg" aria-expanded={full}>
              {full ? "Show less" : "Show all"}
            </button>
          )}
          {hasData && (
            <button type="button" onClick={() => setOpen((o) => !o)} className="mt-1 text-xs text-faint underline underline-offset-4 hover:text-fg" aria-expanded={open}>
              {open ? "Hide details" : "Details"}
            </button>
          )}
          {open && <pre tabIndex={0} className="mt-2 max-h-80 overflow-auto rounded-xl bg-sunken p-3 font-mono text-[11px] leading-relaxed text-muted">{JSON.stringify(e.data, null, 1)}</pre>}
        </div>
        <span className="tabular shrink-0 font-mono text-xs text-faint">{offset ?? clock(e.at)}</span>
      </div>
    </li>
  );
}

export function RunCard({ g, all = false, steps = 14 }: { g: RunGroup; all?: boolean; steps?: number }) {
  const shown = all ? g.events : g.events.filter((e) => FLOOR_KINDS.has(e.kind));
  const last = g.events[g.events.length - 1];
  const running = !["done", "failed"].includes(last.kind);
  const title = g.first.run_title ?? g.first.text.replace(/^Started: /, "");
  const models = g.counts.model ?? 0;
  const tools = g.counts.tool ?? 0;
  return (
    <section className="panel overflow-hidden" aria-label={title}>
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-5 py-3">
        <p className="flex min-w-0 items-center gap-2 text-sm">
          <span className="inline-block size-2 rounded-full" style={{ background: agentColor(g.first.agent) }} aria-hidden />
          <span className="text-muted">{agentName(g.first.agent)}</span>
          <Link href={`/runs/${g.run}`} className="truncate font-display font-semibold hover:underline hover:underline-offset-4">
            {title}
          </Link>
          {running ? (
            <span className="flex items-center gap-1.5 text-xs text-muted">
              <span className="live-dot inline-block size-1.5 rounded-full bg-live" aria-hidden />
              Running
            </span>
          ) : (
            <span className="text-xs text-muted">{last.kind === "failed" ? "Failed" : "Done"}</span>
          )}
        </p>
        <p className="tabular font-mono text-xs text-faint">
          {tools} tool calls · {models} model calls
        </p>
      </header>
      {shown.length ? (
        <ol>{shown.slice(-steps).map((e) => <EventRow key={e.id} e={e} />)}</ol>
      ) : (
        <p className="px-5 py-3 text-sm text-faint">Working: {tools} tool calls so far.</p>
      )}
      {!all && shown.length > 14 && (
        <p className="border-t border-line px-5 py-2 text-xs text-faint">
          <Link href={`/runs/${g.run}`} className="underline underline-offset-4">
            See all {g.events.length} steps
          </Link>
        </p>
      )}
    </section>
  );
}

export function Feed({ events, limit = 6, steps = 14 }: { events: DeskEvent[]; limit?: number; steps?: number }) {
  const groups = groupRuns(events).slice(0, limit);
  if (!groups.length) {
    return <p className="panel px-5 py-4 text-sm text-muted">Nothing has happened yet. Tell Warden what you want, or wait for the scheduled check.</p>;
  }
  return (
    <div className="flex flex-col gap-4">
      {groups.map((g) => (
        <RunCard key={g.run} g={g} steps={steps} />
      ))}
    </div>
  );
}
