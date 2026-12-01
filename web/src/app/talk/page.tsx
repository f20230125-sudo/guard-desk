"use client";

/**
 * Talk: the team room. For everything waiting for Uzair, the agents talk it through from their own
 * records and Warden tells him plainly what they want to do; he answers here. Anyone can ask the
 * team anything; only Uzair (signed in) can ask them to change things, and the server enforces it.
 */
import { Send } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Face } from "@/components/Face";
import { useAct, WriteApproval } from "@/components/Pending";
import { Button, InlineError } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { agentColor, agentName } from "@/lib/format";
import { useLive } from "@/lib/live";
import type { AgentId, Approval, MemoryItem, TalkData, TalkDiscussion, TalkMessage, TalkWaiting } from "@/lib/types";

export default function TalkPage() {
  const { floor } = useLive();
  const [data, setData] = useState<TalkData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api
      .talk()
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  const owner = data?.owner ?? false;
  const [memVersion, setMemVersion] = useState(0);

  return (
    <div className="flex flex-col gap-8">
      <div>
        <p className="eyebrow">Talk</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">The team, talking it over.</h1>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">
          For everything waiting for Uzair, the agents talk it through from their own records, and Warden tells him plainly what they want to do. Anyone can ask
          the team anything; only Uzair can ask them to change things.
        </p>
        <p className="mt-3 inline-flex flex-wrap items-center gap-2 rounded-full border border-line px-3 py-1 text-xs text-muted">
          <span className={`inline-block size-2 rounded-full ${owner ? "bg-live" : "bg-[var(--fg-faint)]"}`} aria-hidden />
          {owner ? (
            "You are signed in as Uzair: the team takes instructions from you."
          ) : (
            <>
              You are a visitor: ask anything; changes are Uzair&apos;s.
              <Link href="/setup" className="underline underline-offset-4 hover:text-fg">
                Sign in
              </Link>
            </>
          )}
        </p>
      </div>
      {error && <InlineError>{error}</InlineError>}

      <section aria-labelledby="waiting" className="flex flex-col gap-4">
        <h2 id="waiting" className="eyebrow">
          Waiting for Uzair {data ? `(${data.waiting.length})` : ""}
        </h2>
        {data && !data.waiting.length && <p className="panel p-5 text-sm text-muted">Nothing is waiting for Uzair right now. When the team wants to write something to GitHub, they talk it over here first.</p>}
        {!data && !error && <p className="panel p-5 text-sm text-muted">Loading.</p>}
        {data?.waiting.map((w) => (
          <Waiting key={w.id} w={w} owner={owner} approval={floor?.approvals.find((a) => a.id === w.id)} onDone={load} />
        ))}
      </section>

      <Remembers owner={owner} version={memVersion} />
      {data && <Chat initial={data.messages} owner={owner} onAction={() => setMemVersion((v) => v + 1)} />}
    </div>
  );
}

function Turn({ agent, text, delay }: { agent: AgentId; text: string; delay: number }) {
  return (
    <li className="rise-in flex items-start gap-3" style={{ animationDelay: `${delay}ms` }}>
      <Face mood="normal" color={agentColor(agent)} size={32} />
      <div className="min-w-0 rounded-2xl rounded-tl-sm border border-line bg-surface px-4 py-2.5">
        <p className="text-xs font-semibold" style={{ color: agentColor(agent) }}>
          {agentName(agent)}
        </p>
        <p className="mt-0.5 text-sm leading-relaxed">{text}</p>
      </div>
    </li>
  );
}

function Waiting({ w, owner, approval, onDone }: { w: TalkWaiting; owner: boolean; approval?: Approval; onDone: () => void }) {
  const [d, setD] = useState<TalkDiscussion | null>(w.discussion);
  const [failed, setFailed] = useState(false);
  const asked = useRef(false);
  useEffect(() => {
    if (d || asked.current) return;
    asked.current = true;
    api
      .discuss(w.id)
      .then(setD)
      .catch(() => setFailed(true));
  }, [d, w.id]);
  const [why, setWhy] = useState("");
  const [saying, setSaying] = useState<"no" | null>(null);
  const [remember, setRemember] = useState(false);
  const fallback = approval ?? ({ id: w.id, thread_id: w.thread_id, case_id: w.case_id, kind: w.kind, title: w.title, request: {}, status: "pending", decision: null, created_at: w.created_at ?? "", decided_at: null } as Approval);
  const { busy, error, done, act } = useAct(fallback);

  return (
    <article id={w.id} className="panel scroll-mt-24 p-5 sm:p-6">
      <p className="eyebrow flex items-center gap-2">
        <span className="inline-block size-2 rounded-full" style={{ background: agentColor("iris") }} aria-hidden />
        {w.kind === "pull_request" ? "A pull request" : "A statement for GitHub"}
      </p>
      <h3 className="mt-1 font-display text-xl font-semibold tracking-tight">{w.title}</h3>

      {!d && !failed && <p className="mt-4 text-sm text-muted">The team is talking it over…</p>}
      {failed && <p className="mt-4 text-sm text-muted">The free models are busy; the discussion will be here shortly. The full write-up is below.</p>}
      {d && (
        <>
          <ol className="mt-4 flex flex-col gap-3" aria-label="The team's discussion">
            {d.turns.map((t, i) => (
              <Turn key={i} agent={t.agent} text={t.text} delay={i * 120} />
            ))}
          </ol>
          <div className="mt-5 rounded-2xl border-2 p-4" style={{ borderColor: agentColor("warden") }}>
            <p className="flex items-center gap-2 text-xs font-semibold" style={{ color: agentColor("warden") }}>
              <Face mood="happy" color={agentColor("warden")} size={24} /> Warden, to Uzair
            </p>
            <p className="mt-2 font-medium leading-relaxed">{d.to_owner.what}</p>
            <p className="mt-1 text-sm leading-relaxed text-muted">{d.to_owner.why}</p>
            <p className="mt-1 text-sm leading-relaxed text-muted">{d.to_owner.changes}</p>
            <p className="mt-2 text-sm font-medium">{d.to_owner.question}</p>
            {owner && !done && (
              <div className="mt-3 flex flex-col gap-2">
                <div className="flex flex-wrap gap-2">
                  <Button variant="primary" disabled={busy} onClick={() => act({ type: "approve" }, "Approved").then(onDone)}>
                    Yes, go ahead
                  </Button>
                  <Button disabled={busy} onClick={() => setSaying((s) => (s ? null : "no"))}>
                    No…
                  </Button>
                </div>
                {saying === "no" && (
                  <div className="flex flex-col gap-2">
                    <input value={why} onChange={(e) => setWhy(e.target.value)} aria-label="Why not" placeholder="Why not? The team replans with your reason" className="w-full rounded-full border border-line-strong bg-surface px-4 py-2 text-sm" />
                    <label className="flex items-center gap-2 text-xs text-muted">
                      <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Remember this for future cases
                    </label>
                    <div>
                      <Button disabled={busy || !why.trim()} onClick={() => act({ type: "reject", feedback: why, remember }, "Set aside").then(onDone)}>
                        Send my answer
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            )}
            {!owner && <p className="mt-2 text-xs text-faint">Only Uzair can answer this. Nothing reaches GitHub without his yes.</p>}
            {done && <p className="mt-2 text-sm text-muted">{done}</p>}
            {error && <p className="mt-2"><InlineError>{error}</InlineError></p>}
          </div>
          {d.source === "records" && <p className="mt-2 text-xs text-faint">Written straight from the case&apos;s records while the models are busy.</p>}
        </>
      )}

      <details className="mt-4">
        <summary className="cursor-pointer text-sm text-muted underline underline-offset-4 hover:text-fg">Iris&apos;s full write-up{owner ? ", to edit before saying yes" : ""}</summary>
        <div className="mt-3">{approval ? <WriteApproval a={approval} owner={owner} /> : <p className="text-sm text-muted">{w.body}</p>}</div>
      </details>
      {w.case_id && (
        <p className="mt-3 text-xs">
          <Link href={`/cases/${w.case_id}`} className="underline underline-offset-4">
            The evidence for this case
          </Link>
        </p>
      )}
    </article>
  );
}

const STARTERS = ["What is waiting for Uzair, in one line each?", "Is anything exploited in the wild?", "Why is the next.js alert harmless?", "What did the team do in the last hour?"];

function Chat({ initial, owner, onAction }: { initial: TalkMessage[]; owner: boolean; onAction: () => void }) {
  const [messages, setMessages] = useState<TalkMessage[]>(initial);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [messages.length, busy]);

  async function send(message: string) {
    const m = message.trim();
    if (!m || busy) return;
    setBusy(true);
    setError(null);
    setText("");
    setMessages((xs) => [...xs, { role: "user", agent: null, text: m, at: new Date().toISOString() }]);
    try {
      const r = await api.say(m);
      setMessages((xs) => [...xs, { role: "agent", agent: "warden", text: r.text, at: new Date().toISOString() }]);
      if (r.done) onAction();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="chat" className="panel flex flex-col p-5 sm:p-6">
      <h2 id="chat" className="eyebrow">
        Ask the team
      </h2>
      <p className="mt-1 text-sm text-muted">
        Warden answers for the team, from their records. {owner ? "You can also tell them what to do: approve, say no, switch auto mode, or give them work." : "Ask anything; if you ask them to change something, they will say it is Uzair's call."}
      </p>
      <div className="mt-4 flex max-h-[520px] min-h-[120px] flex-col gap-3 overflow-y-auto pr-1" role="log" aria-live="polite" tabIndex={0} aria-label="The conversation">
        {messages.map((m, i) =>
          m.role === "user" ? (
            <div key={i} className="ml-auto max-w-[85%] rounded-2xl rounded-tr-sm bg-fg px-4 py-2.5 text-sm leading-relaxed text-bg">
              {m.text}
            </div>
          ) : (
            <div key={i} className="flex max-w-[90%] items-start gap-3">
              <Face mood="normal" color={agentColor(m.agent ?? "warden")} size={30} />
              <div className="whitespace-pre-line rounded-2xl rounded-tl-sm border border-line bg-surface px-4 py-2.5 text-sm leading-relaxed">{m.text}</div>
            </div>
          ),
        )}
        {busy && (
          <div className="flex items-center gap-3 text-sm text-muted">
            <Face mood="normal" color={agentColor("warden")} size={30} talking /> Warden is looking it up…
          </div>
        )}
        {!messages.length && !busy && <p className="text-sm text-faint">Nothing said yet.</p>}
        <div ref={end} />
      </div>
      {!messages.length && (
        <div className="mt-3 flex flex-wrap gap-2">
          {STARTERS.map((s) => (
            <button key={s} type="button" onClick={() => send(s)} className="rounded-full border border-line px-3 py-1 text-left text-xs text-muted hover:bg-surface-2">
              {s}
            </button>
          ))}
        </div>
      )}
      {error && <p className="mt-2"><InlineError>{error}</InlineError></p>}
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <label htmlFor="say" className="sr-only">
          Your message
        </label>
        <input id="say" value={text} onChange={(e) => setText(e.target.value)} placeholder={owner ? "Ask, or tell the team what to do" : "Ask the team anything"} className="min-w-0 flex-1 rounded-full border border-line-strong bg-surface px-4 py-2 text-sm" maxLength={1500} />
        <Button variant="primary" disabled={busy || !text.trim()} type="submit">
          <Send size={14} aria-hidden /> Send
        </Button>
      </form>
    </section>
  );
}

/** What Uzair has told the team to remember. Warden, Mend and Iris read these before they plan,
 *  choose an upgrade or write anything up; Vera does not (her verdicts rest on the code). */
function Remembers({ owner, version }: { owner: boolean; version: number }) {
  const [items, setItems] = useState<MemoryItem[] | null>(null);
  const load = useCallback(() => {
    api
      .memory()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(() => {
    load();
  }, [load, version]);
  return (
    <section aria-labelledby="remember" className="panel p-5 sm:p-6">
      <h2 id="remember" className="eyebrow">
        What the team remembers
      </h2>
      <p className="mt-1 text-sm text-muted">
        What Uzair told them to keep in mind. Warden, Mend and Iris read it before they plan, pick an upgrade or write anything up; Vera does not, because her
        verdicts rest on the code. {owner ? "Tell them in the chat below (\"remember that...\") or remove one here." : "Only Uzair can add or remove one."}
      </p>
      {items === null && <p className="mt-3 text-sm text-muted">Loading.</p>}
      {items && !items.length && <p className="mt-3 text-sm text-faint">Nothing yet.</p>}
      {items && items.length > 0 && (
        <ul className="mt-3 flex flex-col divide-y divide-[var(--line)]">
          {items.map((m) => (
            <li key={m.id} className="flex items-start gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="text-sm">{m.text}</p>
                <p className="mt-0.5 text-xs text-faint">From {m.source}</p>
              </div>
              {owner && (
                <button
                  type="button"
                  onClick={() => api.forget(m.id).then(load)}
                  className="shrink-0 rounded-full border border-line px-2.5 py-1 text-xs text-muted hover:bg-surface-2"
                  aria-label={`Forget: ${m.text}`}
                >
                  Forget
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
