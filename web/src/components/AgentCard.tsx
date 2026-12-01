"use client";

import { Volume2 } from "lucide-react";
import Link from "next/link";
import { agentColor, ago } from "@/lib/format";
import { useNow } from "@/lib/live";
import { plain } from "@/lib/plain";
import { useVoice } from "@/lib/voice";
import type { AgentCardData, AgentId, DeskEvent } from "@/lib/types";
import { Face } from "./Face";

const STATUS_LABEL: Record<string, string> = {
  working: "Working",
  waiting: "Waiting for you",
  idle: "Idle",
};

export function AgentCard({ id, data, mood, compact = false, note }: { id: AgentId; data?: AgentCardData; mood: string; compact?: boolean; note?: string }) {
  const now = useNow();
  const { speaking, playOne, stop } = useVoice();
  const talking = speaking === id;
  const working = data?.status === "working";
  // The last thing the agent did, said plainly; the log line itself stays underneath as detail.
  const said = data?.kind ? plain({ kind: data.kind, text: data.text, agent: id } as DeskEvent) : null;
  return (
    <section className={`panel ${compact ? "p-4" : "p-5"}`} aria-label={data?.name ?? id}>
      <div className="flex items-center gap-4">
        <Face mood={mood} color={agentColor(id)} size={compact ? 44 : 56} talking={talking} />
        <div className="min-w-0">
          <h2 className="font-display text-xl font-semibold tracking-tight">
            <Link href={`/agents/${id}`} className="hover:underline hover:underline-offset-4">
              {data?.name ?? id}
            </Link>
          </h2>
          <p className="eyebrow mt-0.5">{data?.role ?? ""}</p>
        </div>
        <button
          type="button"
          onClick={() => (talking ? stop() : playOne(id))}
          aria-label={talking ? `Stop ${data?.name ?? id}` : `Hear ${data?.name ?? id} introduce ${id === "trace" || id === "herald" ? "herself" : "himself"}`}
          title={talking ? "Stop" : "Hear me"}
          className={`ml-auto shrink-0 rounded-full border border-line p-2 transition hover:bg-surface-2 ${talking ? "text-fg" : "text-faint"}`}
        >
          <Volume2 size={14} aria-hidden />
        </button>
      </div>
      {note && <p className="mt-3 text-xs leading-relaxed text-fg">{note}</p>}
      {said && <p className="mt-3 text-sm font-medium">{said}</p>}
      <p className={`${said ? "mt-1 text-xs" : "mt-3 text-sm"} leading-relaxed text-muted ${compact ? "line-clamp-2" : "line-clamp-3"}`}>{data?.text ?? "Nothing yet."}</p>
      <p className="mt-2 flex items-center gap-2 text-xs text-faint">
        {working && <span className="live-dot inline-block size-1.5 rounded-full bg-live" aria-hidden />}
        {STATUS_LABEL[data?.status ?? "idle"]}
        {data?.at && now !== null && <span>· {ago(data.at, now)}</span>}
      </p>
    </section>
  );
}
