"use client";

import Link from "next/link";
import { use, useEffect, useState } from "react";
import { EventRow } from "@/components/Feed";
import { Notice, StatRow } from "@/components/ui";
import { api } from "@/lib/api";
import { agentName, shortDate } from "@/lib/format";
import { useLive } from "@/lib/live";
import type { DeskEvent, Run } from "@/lib/types";

type Call = { model: string; provider: string; agent: string; tokens_in: number; tokens_out: number; ms: number; cached: boolean; error: string | null };

export default function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { events: live } = useLive();
  const [data, setData] = useState<{ run: Run; events: DeskEvent[]; model_calls: Call[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const last = live.length ? live[live.length - 1].id : 0;

  useEffect(() => {
    api.run(id).then((d) => setData(d as never)).catch((e) => setError(String(e)));
  }, [id, last]);

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!data) return <p className="text-sm text-muted">Loading.</p>;
  const start = new Date(data.events[0]?.at ?? data.run.started_at).getTime();
  const calls = data.model_calls;
  const ok = calls.filter((c) => !c.error);
  const models = [...new Set(ok.map((c) => c.model))];

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">
          <Link href="/" className="hover:underline">Floor</Link> · run
        </p>
        <h1 className="mt-2 font-display text-3xl font-bold tracking-tight sm:text-4xl">{data.run.title}</h1>
        <p className="mt-2 text-sm text-muted">
          {agentName(data.run.agent)}, {shortDate(data.run.started_at)}. {data.run.status === "done" ? "Done." : data.run.status === "waiting" ? "Waiting for the owner." : data.run.status === "failed" ? "Failed." : "Running."} Ran in: {data.run.where}.
        </p>
      </div>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
        <section className="panel overflow-hidden" aria-label="Every step">
          <h2 className="eyebrow px-5 pt-4">Every step ({data.events.length})</h2>
          <ol className="mt-2">
            {data.events.map((e) => (
              <EventRow key={e.id} e={e} offset={`+${((new Date(e.at).getTime() - start) / 1000).toFixed(1)} s`} />
            ))}
          </ol>
        </section>
        <aside className="flex flex-col gap-4 self-start">
          <section className="panel p-5">
            <h2 className="eyebrow">What it used</h2>
            <dl className="mt-2 divide-y divide-line">
              <StatRow label="Model calls" value={ok.length} note={calls.length > ok.length ? `${calls.length - ok.length} refused, fell back` : undefined} />
              <StatRow label="Replayed from cache" value={ok.filter((c) => c.cached).length} />
              <StatRow label="Tokens in" value={ok.reduce((s, c) => s + (c.tokens_in || 0), 0).toLocaleString()} />
              <StatRow label="Tokens out" value={ok.reduce((s, c) => s + (c.tokens_out || 0), 0).toLocaleString()} />
              <StatRow label="Tool calls" value={data.run.counts?.tool_calls ?? 0} />
              <StatRow label="Advisory lookups" value={data.run.counts?.osv_requests ?? 0} />
            </dl>
          </section>
          <section className="panel p-5">
            <h2 className="eyebrow">Models</h2>
            <ul className="mt-2 flex flex-col gap-1 font-mono text-xs text-muted">
              {models.length ? models.map((m) => <li key={m}>{m}: {ok.filter((c) => c.model === m).length} calls</li>) : <li>No model calls.</li>}
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
