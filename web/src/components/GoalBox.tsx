"use client";

import { RefreshCw, Send } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useLive } from "@/lib/live";
import { Button, InlineError } from "./ui";

const EXAMPLES = [
  "Check footnote for serious security problems before my demo on Friday. No major upgrades.",
  "Look at all my Next.js sites for critical advisories and fix what is really exposed.",
  "Is intern-radar affected by anything high or critical? Dev dependencies don't count.",
];

export function GoalBox({ owner }: { owner: boolean }) {
  const { refresh } = useLive();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  async function send() {
    setBusy("goal");
    setError(null);
    setNote(null);
    try {
      const r = await api.goal(text.trim());
      setNote(r.status === "waiting" ? "Warden needs something from you: see below." : r.worker === "dispatched" ? "The team is on it; the worker starts within a minute." : "The team is on it.");
      setText("");
      refresh();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? "Sign in as the owner to give the desk work." : e instanceof Error ? e.message : "That did not go through.");
    } finally {
      setBusy(null);
    }
  }

  async function check() {
    setBusy("check");
    setError(null);
    try {
      const r = await api.check();
      setNote(r.status === "dispatched" ? "Scout's check started in GitHub Actions." : `Scout checked ${r.checked} repositories: ${r.new_cases} new cases.`);
      refresh();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? "Sign in as the owner to start a check." : e instanceof Error ? e.message : "That did not go through.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="panel p-5" aria-label="Tell Warden what you want">
      <label htmlFor="goal" className="eyebrow">Tell Warden what you want</label>
      <textarea
        id="goal"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={3}
        disabled={!owner}
        className="mt-3 w-full rounded-2xl border border-line-strong bg-surface p-3 text-sm leading-relaxed disabled:opacity-60"
        placeholder={owner ? "In your own words: which repositories, how serious, what must not change, by when." : "Sign in as the owner to give the desk work. You can still watch everything."}
      />
      {owner && (
        <div className="mt-2 flex flex-wrap gap-2">
          {EXAMPLES.map((x) => (
            <button key={x} type="button" onClick={() => setText(x)} className="rounded-full border border-line px-3 py-1 text-left text-xs text-muted hover:bg-surface-2">
              {x.length > 64 ? `${x.slice(0, 62)}...` : x}
            </button>
          ))}
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={!owner || !text.trim() || busy !== null} onClick={send}>
          <Send size={14} aria-hidden />
          {busy === "goal" ? "Warden is reading" : "Send to Warden"}
        </Button>
        <Button disabled={!owner || busy !== null} onClick={check}>
          <RefreshCw size={14} aria-hidden />
          {busy === "check" ? "Checking" : "Check now"}
        </Button>
      </div>
      {!owner && (
        <p className="mt-3 text-xs leading-relaxed text-muted">
          Giving the desk work is Uzair&apos;s.{" "}
          <Link href="/setup" className="font-medium text-fg underline underline-offset-4">
            Sign in
          </Link>{" "}
          if you are him; anyone can{" "}
          <Link href="/live#fix" className="font-medium text-fg underline underline-offset-4">
            fix a repository with one click
          </Link>{" "}
          or{" "}
          <Link href="/live#auto" className="font-medium text-fg underline underline-offset-4">
            watch a simulated auto-mode run
          </Link>
          .
        </p>
      )}
      {note && <p className="mt-3 text-sm text-muted">{note}</p>}
      {error && <p className="mt-2"><InlineError>{error}</InlineError></p>}
    </section>
  );
}
