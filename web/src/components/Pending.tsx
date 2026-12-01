"use client";

import Link from "next/link";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { agentColor, agentName } from "@/lib/format";
import { useLive } from "@/lib/live";
import type { Approval } from "@/lib/types";
import { Button, InlineError } from "./ui";
import { Prose } from "@/components/Prose";

type Task = { id: string; agent: string; action: string; target: string; depends_on: string[]; why: string };

export function useAct(a: Approval) {
  const { refresh } = useLive();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  async function act(answer: Record<string, unknown>, label: string) {
    setBusy(true);
    setError(null);
    try {
      const r = await api.resume(a.thread_id, answer);
      setDone(`${label}. ${r.status === "waiting" ? "The desk has another question for you." : r.worker === "dispatched" ? "The worker picks it up within a minute." : "The desk carries on."}`);
      refresh();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? "Sign in as the owner to answer." : e instanceof Error ? e.message : "That did not go through.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, done, act };
}

function Clarify({ a, owner }: { a: Approval; owner: boolean }) {
  const { busy, error, done, act } = useAct(a);
  const [text, setText] = useState("");
  const qs = (a.request.questions as string[]) ?? [];
  return (
    <div>
      <ul className="flex flex-col gap-2 text-sm">
        {qs.map((q) => (
          <li key={q} className="leading-relaxed">{q}</li>
        ))}
      </ul>
      {owner && !done && (
        <form
          className="mt-3 flex flex-col gap-2"
          onSubmit={(ev) => {
            ev.preventDefault();
            if (text.trim()) act({ text }, "Answered");
          }}
        >
          <label className="sr-only" htmlFor={`ans-${a.id}`}>Your answer</label>
          <textarea id={`ans-${a.id}`} value={text} onChange={(e) => setText(e.target.value)} rows={2} className="w-full rounded-2xl border border-line-strong bg-surface p-3 text-sm" placeholder="Your answer" />
          <div>
            <Button variant="primary" type="submit" disabled={busy || !text.trim()}>{busy ? "Sending" : "Answer Warden"}</Button>
          </div>
        </form>
      )}
      {done && <p className="mt-3 text-sm text-muted">{done}</p>}
      {error && <p className="mt-2"><InlineError>{error}</InlineError></p>}
    </div>
  );
}

function PlanReview({ a, owner }: { a: Approval; owner: boolean }) {
  const { busy, error, done, act } = useAct(a);
  const plan = (a.request.plan as { tasks: Task[]; rationale: string }) ?? { tasks: [], rationale: "" };
  const [remove, setRemove] = useState<string[]>([]);
  const [feedback, setFeedback] = useState("");
  return (
    <div>
      <p className="text-sm leading-relaxed text-muted">{plan.rationale}</p>
      <ol className="mt-3 flex flex-col divide-y divide-line rounded-2xl border border-line">
        {plan.tasks.map((t) => (
          <li key={t.id} className="flex items-start gap-3 px-4 py-2.5 text-sm">
            {owner && !done && (
              <input type="checkbox" aria-label={`Drop ${t.id}`} className="mt-1" checked={remove.includes(t.id)} onChange={(e) => setRemove((r) => (e.target.checked ? [...r, t.id] : r.filter((x) => x !== t.id)))} />
            )}
            <span className="tabular w-7 shrink-0 font-mono text-xs text-faint">{t.id}</span>
            <span className="min-w-0 flex-1">
              <span className="font-medium" style={{ color: agentColor(t.agent) }}>{agentName(t.agent)}</span> {t.action}{" "}
              <span className="font-mono text-xs">{t.target}</span>
              {t.depends_on.length > 0 && <span className="text-xs text-faint"> after {t.depends_on.join(", ")}</span>}
              <span className="block text-xs text-muted">{t.why}</span>
            </span>
          </li>
        ))}
      </ol>
      {owner && !done && (
        <div className="mt-3 flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy} onClick={() => act(remove.length ? { type: "edit", remove } : { type: "approve" }, remove.length ? `Approved without ${remove.length} tasks` : "Plan approved")}>
              {remove.length ? `Approve without ${remove.length}` : "Approve the plan"}
            </Button>
            <Button disabled={busy || !feedback.trim()} onClick={() => act({ type: "reject", feedback }, "Sent back")}>Send back</Button>
          </div>
          <label className="sr-only" htmlFor={`fb-${a.id}`}>What should change</label>
          <input id={`fb-${a.id}`} value={feedback} onChange={(e) => setFeedback(e.target.value)} className="w-full rounded-full border border-line-strong bg-surface px-4 py-2 text-sm" placeholder="Or say what should change, then Send back" />
        </div>
      )}
      {done && <p className="mt-3 text-sm text-muted">{done}</p>}
      {error && <p className="mt-2"><InlineError>{error}</InlineError></p>}
    </div>
  );
}

export function WriteApproval({ a, owner }: { a: Approval; owner: boolean }) {
  const { busy, error, done, act } = useAct(a);
  const review = (a.request.review as { title?: string; body?: string; action?: string; concerns?: string[] }) ?? {};
  const ci = (a.request.ci as { status?: string; run_url?: string; reason?: string }) ?? null;
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(review.title ?? "");
  const [body, setBody] = useState(review.body ?? "");
  const [feedback, setFeedback] = useState("");
  const [remember, setRemember] = useState(false);
  const isPr = a.kind === "pull_request";
  return (
    <div>
      <p className="text-sm">
        {isPr ? "Pull request" : "VEX statement (not affected)"}: <span className="font-medium">{review.title}</span>
      </p>
      {isPr && (
        <p className="mt-1 text-xs text-muted">
          CI: {ci?.status ?? "not run"}
          {ci?.reason ? ` (${ci.reason})` : ""}
          {ci?.run_url && (
            <a href={ci.run_url} target="_blank" rel="noopener noreferrer" className="ml-2 underline underline-offset-4">Open the run</a>
          )}
        </p>
      )}
      {editing ? (
        <div className="mt-3 flex flex-col gap-2">
          <input value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Title" className="w-full rounded-full border border-line-strong bg-surface px-4 py-2 text-sm" />
          <textarea value={body} onChange={(e) => setBody(e.target.value)} aria-label="Body" rows={10} className="w-full rounded-2xl border border-line-strong bg-surface p-3 font-mono text-xs" />
        </div>
      ) : (
        <div tabIndex={0} role="region" aria-label="The write-up" className="mt-3 max-h-72 overflow-auto rounded-2xl bg-sunken p-4 text-sm leading-relaxed text-muted"><Prose text={review.body ?? ""} /></div>
      )}
      {review.concerns && review.concerns.length > 0 && <p className="mt-2 text-xs text-muted">Iris&apos;s concerns: {review.concerns.join("; ")}</p>}
      {a.case_id && (
        <p className="mt-2 text-xs">
          <Link href={`/cases/${a.case_id}`} className="underline underline-offset-4">The evidence for this case</Link>
        </p>
      )}
      {owner && !done && (
        <div className="mt-3 flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy} onClick={() => act(editing ? { type: "edit", title, body } : { type: "approve" }, "Approved")}>
              {isPr ? "Approve: open the pull request" : "Approve: record the statement"}
            </Button>
            <Button disabled={busy} onClick={() => setEditing((x) => !x)}>{editing ? "Stop editing" : "Edit first"}</Button>
            <Button disabled={busy || !feedback.trim()} onClick={() => act({ type: "reject", feedback, remember }, "Rejected")}>Reject</Button>
          </div>
          <input value={feedback} onChange={(e) => setFeedback(e.target.value)} aria-label="Why you reject it" className="w-full rounded-full border border-line-strong bg-surface px-4 py-2 text-sm" placeholder="Why not? Warden replans with your reason" />
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Make this a standing order for future cases
          </label>
        </div>
      )}
      {done && <p className="mt-3 text-sm text-muted">{done}</p>}
      {error && <p className="mt-2"><InlineError>{error}</InlineError></p>}
    </div>
  );
}

const WHO: Record<string, string> = { clarify: "warden", plan: "warden", decision: "warden", pull_request: "iris", vex: "iris" };

export function Pending({ approvals, owner }: { approvals: Approval[]; owner: boolean }) {
  if (!approvals.length) return null;
  return (
    <section className="flex flex-col gap-4" aria-label="Waiting for you">
      {approvals.map((a) => (
        <div key={a.id} className="panel border-line-strong p-5">
          <p className="eyebrow flex items-center gap-2">
            <span className="inline-block size-2 rounded-full" style={{ background: agentColor(WHO[a.kind] ?? "warden") }} aria-hidden />
            {agentName(WHO[a.kind] ?? "warden")} is waiting for {owner ? "you" : "the owner"}
          </p>
          <h2 className="mt-2 font-display text-lg font-semibold tracking-tight">{a.title}</h2>
          <div className="mt-3">
            {a.kind === "clarify" && <Clarify a={a} owner={owner} />}
            {a.kind === "plan" && <PlanReview a={a} owner={owner} />}
            {(a.kind === "pull_request" || a.kind === "vex") && (
              <p className="text-sm leading-relaxed text-muted">
                {a.kind === "pull_request" ? "A pull request is ready" : "A statement that this repository is not affected is ready"}. The team
                talked it through; read what they want to do, in plain words, and {owner ? "answer them" : "see what they recommend"}.{" "}
                <Link href={`/talk#${a.id}`} className="font-medium text-fg underline underline-offset-4">
                  Open the discussion
                </Link>
              </p>
            )}
          </div>
          {!owner && <p className="mt-3 text-xs text-faint">Only the owner can answer. Nothing reaches GitHub without that answer.</p>}
        </div>
      ))}
    </section>
  );
}
