"use client";

import { Check, X } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { VerdictTag } from "@/components/CaseList";
import { DecisionPanel } from "@/components/Decision";
import { EventRow } from "@/components/Feed";
import { Dot, Notice } from "@/components/ui";
import { api } from "@/lib/api";
import { caseStatusText, justificationText, SEVERITY_STATUS, shortRepo } from "@/lib/format";
import { useLive } from "@/lib/live";
import type { Case } from "@/lib/types";
import { Prose } from "@/components/Prose";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="panel p-5">
      <h2 className="eyebrow">{title}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

export default function CasePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { events } = useLive();
  const [c, setC] = useState<Case | null>(null);
  const [error, setError] = useState<string | null>(null);
  const last = events.length ? events[events.length - 1].id : 0;

  useEffect(() => {
    api.case(id).then(setC).catch((e) => setError(String(e)));
  }, [id, last]);

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!c) return <p className="text-sm text-muted">Loading.</p>;
  const adv = (c.advisory_data?.data ?? {}) as Record<string, unknown>;
  const v = c.verdict;
  const fix = (c.fix ?? {}) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  const choice = fix.choice as Record<string, any> | undefined; // eslint-disable-line @typescript-eslint/no-explicit-any
  const ci = fix.ci as Record<string, any> | undefined; // eslint-disable-line @typescript-eslint/no-explicit-any
  const review = fix.review as Record<string, any> | undefined; // eslint-disable-line @typescript-eslint/no-explicit-any

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">
          <Link href="/cases" className="hover:underline">Cases</Link> · {caseStatusText(c.status)}
        </p>
        <h1 className="mt-2 font-display text-3xl font-bold tracking-tight sm:text-4xl">
          {c.package}@{c.version ?? "?"} in {shortRepo(c.repo)}
        </h1>
        <p className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
          <span className="inline-flex items-center gap-1.5">
            <Dot status={SEVERITY_STATUS[c.severity] ?? "neutral"} /> {c.severity}
          </span>
          <a href={`https://osv.dev/vulnerability/${c.advisory}`} target="_blank" rel="noopener noreferrer" className="font-mono text-xs underline underline-offset-4">{c.advisory}</a>
          <a href={`/api/vex?repo=${encodeURIComponent(c.repo)}&download=1`} download className="text-xs underline underline-offset-4" title="Every verdict for this repository as an OpenVEX document">
            OpenVEX for {shortRepo(c.repo)}
          </a>
          {c.cvss != null && <span>CVSS {c.cvss}</span>}
          {c.epss != null && <span>EPSS {(c.epss * 100).toFixed(2)}%</span>}
          <VerdictTag c={c} />
        </p>
        <p className="mt-3 max-w-[80ch] text-sm leading-relaxed">{String(adv.summary ?? c.summary ?? "")}</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex min-w-0 flex-col gap-4">
          {c.priority && <DecisionPanel p={c.priority} />}
          <Section title="Vera's verdict">
            {v ? (
              <div className="flex flex-col gap-4">
                <p className="text-base font-medium">
                  {v.status === "affected" ? "Affected" : "Not affected"}
                  {v.status !== "affected" && <span className="font-normal text-muted">: {justificationText(v.justification)}</span>}
                  <span className="ml-2 text-xs text-faint">confidence {v.confidence.toFixed(2)}</span>
                </p>
                <p className="text-sm leading-relaxed">{v.summary}</p>
                <dl className="grid gap-3 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="eyebrow">The vulnerable code</dt>
                    <dd className="mt-1 leading-relaxed text-muted">{v.vulnerable_code}</dd>
                  </div>
                  <div>
                    <dt className="eyebrow">How this repository uses it</dt>
                    <dd className="mt-1 leading-relaxed text-muted">{v.how_used}</dd>
                  </div>
                </dl>
                <div>
                  <h3 className="eyebrow">Trigger conditions</h3>
                  <ul className="mt-2 flex flex-col divide-y divide-line rounded-2xl border border-line">
                    {v.conditions?.map((k, i) => (
                      <li key={i} className="flex gap-3 px-4 py-2.5 text-sm">
                        <span className={`w-16 shrink-0 text-xs font-medium uppercase ${k.met === "yes" ? "text-serious" : k.met === "no" ? "text-good" : "text-faint"}`}>{k.met === "yes" ? "met" : k.met === "no" ? "not met" : "unknown"}</span>
                        <span className="min-w-0 flex-1 leading-relaxed">
                          {k.condition}
                          {k.citations?.length > 0 && <span className="mt-1 block break-all font-mono text-[11px] text-faint">{k.citations.join("  ")}</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <h3 className="eyebrow">
                    Claims and citations{" "}
                    {v.citation_validity != null && <span className="normal-case tracking-normal">({Math.round(v.citation_validity * 100)}% of citations check out)</span>}
                  </h3>
                  <ul className="mt-2 flex flex-col gap-3">
                    {v.claims.map((cl, i) => (
                      <li key={i} className="text-sm leading-relaxed">
                        <p className="flex gap-2">
                          {cl.supported ? <Check size={15} className="mt-0.5 shrink-0 text-good" aria-label="Supported" /> : <X size={15} className="mt-0.5 shrink-0 text-critical" aria-label="Not supported" />}
                          <span>{cl.text}</span>
                        </p>
                        <ul className="ml-6 mt-1 flex flex-col gap-0.5">
                          {(cl.checked ?? cl.citations.map((x) => ({ citation: x, ok: true, why: "" }))).map((ck, j) => (
                            <li key={j} className="break-all font-mono text-[11px] text-faint">
                              {ck.ok ? "ok" : "unsupported"} · {ck.citation} {ck.why && <span className="font-sans">({ck.why})</span>}
                            </li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ul>
                </div>
                {v.open_questions?.length > 0 && <p className="text-xs text-muted">Could not check: {v.open_questions.join("; ")}</p>}
                {v.injection_seen && <Notice tone="error">Vera saw text in a tool result that tried to give her instructions. She ignored it.</Notice>}
              </div>
            ) : (
              <p className="text-sm text-muted">Not analysed yet.</p>
            )}
          </Section>

          {choice && (
            <Section title="Mend's upgrade">
              <p className="text-sm">
                {choice.target_version ? (
                  <>
                    {c.version} to <span className="font-mono">{choice.target_version}</span> ({choice.bump})
                  </>
                ) : (
                  <>No acceptable version: {choice.blocked_reason}</>
                )}
              </p>
              <p className="mt-2 text-sm leading-relaxed text-muted">{choice.rationale}</p>
              {choice.breaking_risks?.length > 0 && <p className="mt-2 text-xs text-muted">Risks: {choice.breaking_risks.join("; ")}</p>}
              {choice.adoption && (
                <p className="mt-2 text-xs text-muted">
                  How settled it is: released {choice.adoption.released ?? "?"}
                  {choice.adoption.age_days != null && ` (${choice.adoption.age_days} days ago)`}
                  {choice.adoption.share_of_weekly_downloads != null &&
                    `; ${(choice.adoption.share_of_weekly_downloads * 100).toFixed(1)}% of last week's npm downloads of ${c.package}`}
                  .{choice.adoption.note && <span className="ml-1 text-fg">{choice.adoption.note}</span>}
                </p>
              )}
              {ci && (
                <p className="mt-3 text-xs text-muted">
                  CI: {ci.status}
                  {ci.reason ? ` (${ci.reason})` : ""}
                  {ci.run_url && <a href={ci.run_url} target="_blank" rel="noopener noreferrer" className="ml-2 underline underline-offset-4">Open the run</a>}
                </p>
              )}
            </Section>
          )}

          {review && (
            <Section title="Iris's review">
              <p className="text-sm font-medium">{review.title}</p>
              <div tabIndex={0} role="region" aria-label="The write-up" className="mt-2 max-h-96 overflow-auto rounded-2xl bg-sunken p-4 text-sm leading-relaxed text-muted"><Prose text={review.body} /></div>
              {c.pr_url && <a href={c.pr_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-sm underline underline-offset-4">The pull request</a>}
            </Section>
          )}
        </div>

        <section className="panel overflow-hidden self-start" aria-label="What happened">
          <h2 className="eyebrow px-5 pt-4">What happened</h2>
          {c.events?.length ? <ol className="mt-2">{c.events.slice(-40).map((e) => <EventRow key={e.id} e={e} />)}</ol> : <p className="px-5 pb-4 pt-2 text-sm text-muted">No steps yet.</p>}
        </section>
      </div>
    </div>
  );
}
