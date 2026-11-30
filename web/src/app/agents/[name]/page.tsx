"use client";

import { use, useEffect, useState } from "react";
import { EventRow } from "@/components/Feed";
import { Face } from "@/components/Face";
import { Notice } from "@/components/ui";
import { api } from "@/lib/api";
import { agentColor } from "@/lib/format";
import type { DeskEvent } from "@/lib/types";

type Agent = { name: string; role: string; voice: string; duty: string; models: { model: string; n: number; tin: number; tout: number }[]; recent: DeskEvent[] };

export default function AgentPage({ params }: { params: Promise<{ name: string }> }) {
  const { name } = use(params);
  const [a, setA] = useState<Agent | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.agent(name).then((d) => setA(d as unknown as Agent)).catch((e) => setError(String(e)));
  }, [name]);
  if (error) return <Notice tone="error">{error}</Notice>;
  if (!a) return <p className="text-sm text-muted">Loading.</p>;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">The agent</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">Who {a.name} is.</h1>
      </div>
      <div className="grid gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
        <div className="flex flex-col gap-4">
          <section className="panel p-5">
            <div className="flex items-center gap-4">
              <Face mood="normal" color={agentColor(name)} size={64} />
              <div>
                <h2 className="font-display text-2xl font-semibold tracking-tight">{a.name}</h2>
                <p className="eyebrow mt-0.5">{a.role}</p>
              </div>
            </div>
            <p className="mt-4 text-sm leading-relaxed text-muted">{a.duty}</p>
          </section>
          <section className="panel p-5">
            <h2 className="font-display text-lg font-semibold">Voice</h2>
            <p className="mt-2 text-sm leading-relaxed text-muted">{a.voice}</p>
          </section>
          <section className="panel p-5">
            <h2 className="eyebrow">Models it has used</h2>
            <ul className="mt-2 flex flex-col gap-1 font-mono text-xs text-muted">
              {a.models.length ? a.models.map((m) => <li key={m.model}>{m.model}: {m.n} calls, {(m.tin ?? 0).toLocaleString()} tokens in</li>) : <li>None yet.</li>}
            </ul>
          </section>
        </div>
        <section className="panel overflow-hidden self-start">
          <h2 className="eyebrow px-5 pt-4">Recently</h2>
          {a.recent.length ? <ol className="mt-2">{a.recent.map((e) => <EventRow key={e.id} e={e} />)}</ol> : <p className="px-5 pb-4 pt-2 text-sm text-muted">Nothing yet.</p>}
        </section>
      </div>
    </div>
  );
}
