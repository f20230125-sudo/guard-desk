"use client";

import Link from "next/link";
import { agentColor, ago } from "@/lib/format";
import { useNow } from "@/lib/live";
import type { AgentCardData, AgentId } from "@/lib/types";
import { Face } from "./Face";

const STATUS_LABEL: Record<string, string> = {
  working: "Working",
  waiting: "Waiting for you",
  idle: "Idle",
};

export function AgentCard({ id, data, mood, compact = false }: { id: AgentId; data?: AgentCardData; mood: string; compact?: boolean }) {
  const now = useNow();
  const working = data?.status === "working";
  return (
    <section className={`panel ${compact ? "p-4" : "p-5"}`} aria-label={data?.name ?? id}>
      <div className="flex items-center gap-4">
        <Face mood={mood} color={agentColor(id)} size={compact ? 44 : 56} />
        <div className="min-w-0">
          <h2 className="font-display text-xl font-semibold tracking-tight">
            <Link href={`/agents/${id}`} className="hover:underline hover:underline-offset-4">
              {data?.name ?? id}
            </Link>
          </h2>
          <p className="eyebrow mt-0.5">{data?.role ?? ""}</p>
        </div>
      </div>
      <p className={`mt-3 text-sm leading-relaxed text-muted ${compact ? "line-clamp-2" : "line-clamp-4"}`}>{data?.text ?? "Nothing yet."}</p>
      <p className="mt-2 flex items-center gap-2 text-xs text-faint">
        {working && <span className="live-dot inline-block size-1.5 rounded-full bg-live" aria-hidden />}
        {STATUS_LABEL[data?.status ?? "idle"]}
        {data?.at && now !== null && <span>· {ago(data.at, now)}</span>}
      </p>
    </section>
  );
}
