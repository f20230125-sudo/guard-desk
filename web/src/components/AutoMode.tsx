"use client";

/**
 * Auto mode: when it is on, the team picks the next repository itself (the one with the most
 * unchecked critical and high alerts) and works on it without asking first. Anything that would
 * reach GitHub still waits for Uzair's yes. Only the owner can switch it; everyone can see it.
 */
import { Bot } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { newThreadId } from "@/lib/fix";
import { useLive } from "@/lib/live";

export function AutoMode() {
  const { floor, refresh } = useLive();
  const router = useRouter();
  const [next, setNext] = useState<string | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const on = !!floor?.auto?.on;
  const owner = !!floor?.owner;
  const waiting = floor?.approvals.filter((a) => a.kind === "pull_request" || a.kind === "vex").length ?? 0;

  useEffect(() => {
    api
      .auto()
      .then((a) => setNext(a.next))
      .catch(() => setNext(null));
  }, [on]);

  async function toggle() {
    setBusy(true);
    setError(null);
    try {
      if (on) {
        await api.setAuto(false);
        refresh();
      } else {
        // Open the first run's page at once; the switch starts it under this id.
        const tid = newThreadId();
        api.setAuto(true, tid).then(refresh).catch((e) => setError(String(e.message ?? e)));
        router.push(`/fix/${tid}`);
      }
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="auto" className="panel flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
      <div className={`flex size-11 shrink-0 items-center justify-center rounded-full border ${on ? "border-live text-live" : "border-line-strong text-faint"}`}>
        <Bot size={20} aria-hidden className={on ? "sound-pulse" : ""} />
      </div>
      <div className="min-w-0 flex-1">
        <h2 id="auto" className="flex items-center gap-2 font-display text-lg font-semibold">
          Auto mode
          <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${on ? "bg-live text-bg" : "border border-line text-muted"}`}>{on ? "On" : "Off"}</span>
        </h2>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          {on
            ? "The team picks the next repository itself every few hours and works on it without asking first. Anything that would reach GitHub still waits for Uzair's yes."
            : "When it is on, the team picks a repository itself and works on it without asking first. Anything that would reach GitHub still waits for Uzair's yes."}{" "}
          {next ? (
            <>
              Next pick: <span className="font-mono text-fg">{next.split("/").pop()}</span>.
            </>
          ) : next === null ? (
            "Nothing urgent to pick right now."
          ) : null}
        </p>
        {waiting > 0 && (
          <p className="mt-1 text-sm">
            <Link href="/" className="font-medium underline underline-offset-4">
              {waiting} {waiting === 1 ? "change waits" : "changes wait"} for Uzair&apos;s yes
            </Link>
          </p>
        )}
        {error && <p className="mt-1 text-sm text-critical">{error}</p>}
      </div>
      {owner ? (
        <button
          type="button"
          role="switch"
          aria-checked={on}
          aria-label="Auto mode"
          disabled={busy}
          onClick={toggle}
          className={`relative h-8 w-14 shrink-0 rounded-full transition ${on ? "bg-live" : "bg-surface-3"} disabled:opacity-50`}
        >
          <span className={`absolute top-1 size-6 rounded-full bg-white shadow transition-all ${on ? "left-7" : "left-1"}`} />
        </button>
      ) : (
        <div className="flex shrink-0 flex-col items-start gap-1.5 sm:items-end">
          <button
            type="button"
            onClick={() => router.push(`/fix/${newThreadId()}?simulate=auto`)}
            className="inline-flex items-center gap-2 rounded-full bg-fg px-4 py-2 text-sm font-medium text-bg hover:opacity-90"
          >
            <Bot size={15} aria-hidden /> Watch a simulated run
          </button>
          <p className="text-xs text-faint">
            The real switch is Uzair&apos;s.{" "}
            <Link href="/setup" className="underline underline-offset-4 hover:text-fg">
              Sign in
            </Link>
          </p>
        </div>
      )}
    </section>
  );
}
