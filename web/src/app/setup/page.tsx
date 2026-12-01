"use client";

import { useEffect, useState } from "react";
import { Button, InlineError } from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useLive } from "@/lib/live";

type Order = { id: number; text: string; rule: Record<string, unknown>; active: boolean; created_at: string };

function Row({ label, ok, note }: { label: string; ok: boolean; note: string }) {
  return (
    <li className="flex items-baseline justify-between gap-4 py-2 text-sm">
      <span>{label}</span>
      <span className="text-right text-muted">
        <span className={`mr-2 inline-block size-2 rounded-full ${ok ? "bg-live" : "bg-faint"}`} aria-hidden />
        {note}
      </span>
    </li>
  );
}

export default function SetupPage() {
  const { floor, refresh } = useLive();
  const [orders, setOrders] = useState<Order[]>([]);
  const [pass, setPass] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.orders().then(setOrders).catch(() => {});
  }, []);
  const c = floor?.config;
  const active = orders.find((o) => o.active);
  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">Setup</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">What the desk may do.</h1>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="panel p-5" id="sign-in">
          <h2 className="eyebrow">Owner</h2>
          {floor?.owner ? (
            <div className="mt-3 flex items-center justify-between gap-3">
              <p className="text-sm text-muted">Signed in. You can give the desk work, answer its questions and approve.</p>
              <Button onClick={async () => { await api.logout(); refresh(); }}>Sign out</Button>
            </div>
          ) : (
            <form className="mt-3 flex flex-col gap-2" onSubmit={async (e) => { e.preventDefault(); setError(null); try { await api.login(pass); setPass(""); refresh(); } catch { setError("That passcode is not right."); } }}>
              <label htmlFor="pass" className="text-sm text-muted">The owner passcode. Visitors can watch everything without it.</label>
              <input id="pass" type="password" autoComplete="current-password" value={pass} onChange={(e) => setPass(e.target.value)} className="w-full rounded-full border border-line-strong bg-surface px-4 py-2 text-sm" />
              <div><Button variant="primary" type="submit" disabled={!pass}>Sign in</Button></div>
              {error && <InlineError>{error}</InlineError>}
            </form>
          )}
        </section>
        <section className="panel p-5">
          <h2 className="eyebrow">Switches</h2>
          <ul className="mt-2 divide-y divide-line">
            <Row label="Dry-run" ok={c?.dry_run ?? true} note={c?.dry_run ? "On: approving only rehearses a pull request" : "Off: an approved pull request is opened for real"} />
            <Row label="GitHub token" ok={c?.github_token ?? false} note={c?.github_token ? "Set: CI verification and pull requests work" : "Not set: public reads only, no CI, no pull requests"} />
            <Row label="Gemini" ok={c?.gemini ?? false} note={c?.gemini ? "Key set (free tier)" : "No key"} />
            <Row label="Groq (backup)" ok={c?.groq ?? false} note={c?.groq ? "Key set (free tier)" : "No key"} />
            <Row label="OpenRouter (optional)" ok={c?.openrouter ?? false} note={c?.openrouter ? "Key set" : "Not used"} />
            <Row label="Database" ok={!!c} note={c?.database ?? ""} />
          </ul>
          {c?.faults?.length ? <p className="mt-3 text-xs text-muted">Fault injection on: {c.faults.join(", ")}</p> : null}
        </section>
      </div>
      <section className="panel p-5">
        <h2 className="eyebrow">Standing orders</h2>
        {active ? (
          <div className="mt-3">
            <p className="text-sm">&ldquo;{active.text}&rdquo;</p>
            <OrderList rule={active.rule as Record<string, unknown>} />
            <p className="mt-2 text-xs text-faint">Since {shortDate(active.created_at)}. Warden reads these before every plan.</p>
          </div>
        ) : (
          <p className="mt-3 text-sm text-muted">None yet. Tell Warden what you want on the Floor.</p>
        )}
      </section>
    </div>
  );
}

/** The standing orders as Warden understood them, in plain words. */
function OrderList({ rule }: { rule: Record<string, unknown> }) {
  const repos = (rule.repos as string[] | undefined) ?? [];
  const freeze = (rule.freeze as { package?: string; until?: string | null }[] | undefined) ?? [];
  const rows: [string, string][] = [
    ["Repositories", repos.length ? repos.join(", ") : "All watched repositories"],
    ["Lowest severity that counts", String(rule.severity_min ?? "moderate")],
    ["Dev-only dependencies", rule.include_dev ? "Count" : "Do not count"],
    ["Major-version upgrades", rule.allow_major ? "Allowed" : "Not allowed"],
    ["Frozen packages", freeze.length ? freeze.map((f) => (f.until ? `${f.package} until ${f.until}` : f.package)).join(", ") : "None"],
    ["Deadline", rule.deadline ? String(rule.deadline) : "None"],
    ["Pull requests", rule.open_prs === false ? "Report only" : "Prepare them (always after approval)"],
  ];
  return (
    <div className="mt-3 rounded-2xl bg-sunken p-4">
      <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[max-content_1fr]">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-muted">{k}</dt>
            <dd className="text-fg">{v}</dd>
          </div>
        ))}
      </dl>
      {typeof rule.notes === "string" && rule.notes && <p className="mt-3 text-xs leading-relaxed text-muted">Notes: {rule.notes}</p>}
    </div>
  );
}
