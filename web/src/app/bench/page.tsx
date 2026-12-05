"use client";

import { useEffect, useState } from "react";
import { Notice } from "@/components/ui";
import { api } from "@/lib/api";
import { justificationText } from "@/lib/format";

type Metrics = { accuracy: number; precision: number; recall: number; f1: number; n?: number };
type VexSummary = {
  updated: string;
  subset: string;
  runs: number;
  ours: { status: Metrics; justification: { accuracy: number; macro_f1: number; weighted_f1: number }; failed_runs: number; citation_validity_mean: number | null };
  baselines: Record<string, Metrics & { note?: string }>;
  paper_agents: Record<string, { f1: number; note?: string }>;
  cases: { task_id: string; gold_status: string; gold_category: string; pred_status: string | null; pred_category: string | null; models?: string[]; seconds?: number; steps?: number }[];
};

type TrainRun = {
  tag: string | null;
  label: string;
  pending?: boolean;
  parts?: { tag: string; cases: number; main_model: string | null }[] | null;
  n?: number;
  complete?: boolean;
  status?: Metrics;
  justification_accuracy?: number;
  failed_runs?: number;
  by_language?: Record<string, { n: number; accuracy: number; f1: number; justification_accuracy: number }>;
  cost?: Cost | null;
};
type Cost = { cases_measured: number; model_calls: number; calls_per_case: number; tokens: number; by_model: Record<string, number>; usd: number };
type Training = {
  updated: string;
  split: { test: number; dev: number; test_by_language: Record<string, number>; rule: string; frozen: string };
  test: {
    version_matching: Metrics;
    before: TrainRun;
    after: TrainRun;
    after_without_lessons: TrainRun;
    paired_before_after: { cases: number; fixed: number; broke: number } | null;
    paired_same_model?: { cases: number; fixed: number; broke: number } | null;
    before_same_cases?: TrainRun | null;
  };
  dev_go_java?: { before: TrainRun; after: TrainRun };
  lessons: { count: number; from_mistakes: number; failure_analyses_written: number };
};

const pct = (x: number | null | undefined) => (x == null ? "-" : `${(x * 100).toFixed(1)}%`);
const short = (label: string) => label.split(",")[0];
const millions = (n: number) => `${(n / 1e6).toFixed(1)} million`;

function CostLine({ name, c }: { name: string; c: Cost }) {
  const models = Object.entries(c.by_model)
    .sort((a, b) => b[1] - a[1])
    .map(([m, n]) => `${m} ${n}`)
    .join(", ");
  return (
    <li>
      {name}: {c.model_calls} model calls over {c.cases_measured} cases (about {c.calls_per_case} a case), {millions(c.tokens)} tokens ({models}). Cost:
      ${c.usd.toFixed(2)}.
    </li>
  );
}

function TrainingSection({ t }: { t: Training }) {
  // A run that was planned but not done (the ablation) is left out rather than shown as a gap.
  const runs: TrainRun[] = [t.test.before, t.test.before_same_cases, t.test.after, t.test.after_without_lessons].filter(
    (r, i): r is TrainRun => !!r && (i === 0 || i === 2 || !r.pending),
  );
  const partial = !t.test.after.pending && t.test.after.complete === false;
  const parts = t.test.after.parts && t.test.after.parts.length > 1 ? t.test.after.parts : null;
  const same = parts ? t.test.paired_same_model : null;
  const model = (m: string | null) => (m ?? "another model").replace("gemini-", "Gemini ").replace("-flash-lite", " Flash-Lite");
  const langs = Object.keys(t.split.test_by_language).sort();
  const p = t.test.paired_before_after;
  return (
    <section tabIndex={0} aria-labelledby="training" className="panel overflow-x-auto p-5">
      <h2 id="training" className="eyebrow">Training: Go and Java, cases Vera had never seen</h2>
      <p className="mt-2 max-w-[80ch] text-sm leading-relaxed text-muted">
        v3 was built on the 20 Python cases. The 55 Go and Java cases were split before any of them was run (on {t.split.frozen.split(" ")[0]}): {t.split.dev - 20} for
        tuning, {t.split.test} held out and run at most once, never studied. Training here means better tools (Maven and Gradle builds, Go and Java imports and
        entry points, the Go team&apos;s call graph), lessons ({t.lessons.count} past cases with a checked answer, {t.lessons.from_mistakes} of them
        written up from mistakes; none from a held-out case), and review: a judge on another model family, a second independent investigation when
        Vera is unsure, and a referee for the reason. The free models themselves are not retrained.
      </p>
      <table className="mt-4 w-full min-w-[620px] text-sm">
        <thead className="text-left text-xs text-faint">
          <tr>
            <th className="py-2 font-medium">On the {t.split.test} held-out cases</th>
            <th className="font-medium">Right</th>
            <th className="font-medium">F1</th>
            <th className="font-medium">Reason right</th>
            {langs.map((l) => (
              <th key={l} className="font-medium">
                {l === "go" ? "Go" : l === "java" ? "Java" : l} ({t.split.test_by_language[l]})
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="tabular divide-y divide-line">
          <tr className="text-muted">
            <td className="py-2">Version matching (flags everything)</td>
            <td>{pct(t.test.version_matching.accuracy)}</td>
            <td>{pct(t.test.version_matching.f1)}</td>
            <td>-</td>
            {langs.map((l) => (
              <td key={l}>-</td>
            ))}
          </tr>
          {runs.map((r) => (
            <tr key={r.label} className={r === t.test.after ? "font-medium" : ""}>
              <td className="py-2">
                {r.label}
                {!r.pending && r.complete === false ? <span className="block text-xs text-faint">{r.n} of {t.split.test} cases so far</span> : null}
              </td>
              {r.pending ? (
                <td colSpan={3 + langs.length} className="text-xs text-faint">
                  not run yet
                </td>
              ) : (
                <>
                  <td>{pct(r.status?.accuracy)}</td>
                  <td>{pct(r.status?.f1)}</td>
                  <td>{pct(r.justification_accuracy)}</td>
                  {langs.map((l) => (
                    <td key={l}>{pct(r.by_language?.[l]?.accuracy)}</td>
                  ))}
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {partial && p && (
        <p className="mt-3 text-xs text-faint">
          The held-out run was stopped after {t.test.after.n} of the {t.split.test} cases
          {parts && same
            ? ` (${parts[0].cases} on ${model(parts[0].main_model)}, the model v3 ran on, and ${parts
                .slice(1)
                .filter((x) => x.cases)
                .map((x) => `${x.cases} on ${model(x.main_model)}`)
                .join(", ")} run alongside it to save time)`
            : ""}
          : each case takes about ten minutes and most of a laptop&apos;s memory, and the submission date came first. So compare v5 with
          the v3 row on the same cases, not with v3&apos;s full row. Case by case: {p.fixed} that v3 got wrong are now right, {p.broke} that
          v3 got right are now wrong{same ? `; on the ${same.cases} cases where only the code changed, ${same.fixed} and ${same.broke}` : ""}.
          Few of these cases are truly affected, so F1 swings with a single case.
        </p>
      )}
      {!partial && parts && same && (
        <p className="mt-3 text-xs text-faint">
          The pinned model&apos;s free daily quota ({model(parts[0].main_model)}, the model v3 ran on) covered {parts[0].cases} of the{" "}
          {t.split.test} cases before the submission date; the other{" "}
          {parts
            .slice(1)
            .filter((x) => x.cases)
            .map((x) => `${x.cases} ran on ${model(x.main_model)}`)
            .join(", ")}{" "}
          with the same code, so the {short(t.test.after.label)} row mixes two models. On the {same.cases} cases where only the code changed:{" "}
          {same.fixed} that v3 got wrong are now right, {same.broke} that v3 got right are now wrong.
        </p>
      )}
      {!partial && p && (
        <p className="mt-3 text-xs text-faint">
          Case by case, {short(t.test.after.label)} against {short(t.test.before.label)} on the same {p.cases} cases: {p.fixed} that v3 got wrong are now right, {p.broke} that v3 got right are now
          wrong. With this few cases, read the difference as a direction, not a precise size.
        </p>
      )}
      {t.dev_go_java && !t.dev_go_java.before.pending && !t.dev_go_java.after.pending && (
        <p className="mt-2 text-xs text-faint">
          On the {t.dev_go_java.after.n} tuning cases (used while building, so not a fair score): {short(t.test.before.label)}{" "}
          {pct(t.dev_go_java.before.status?.accuracy)} right, {short(t.dev_go_java.after.label)} {pct(t.dev_go_java.after.status?.accuracy)}; reason
          right {pct(t.dev_go_java.before.justification_accuracy)} and {pct(t.dev_go_java.after.justification_accuracy)}. The same code run twice
          can differ by a case or two.
        </p>
      )}
      {(t.test.after.cost || t.dev_go_java?.after.cost) && (
        <div className="mt-3 text-xs text-faint">
          <p>What it cost, from the log of every model call (all on free tiers):</p>
          <ul className="mt-1 list-disc pl-5">
            {t.test.after.cost && <CostLine name={`${short(t.test.after.label)} on the held-out cases`} c={t.test.after.cost} />}
            {t.dev_go_java?.after.cost && <CostLine name={`${short(t.dev_go_java.after.label)} on the tuning cases`} c={t.dev_go_java.after.cost} />}
          </ul>
        </div>
      )}
    </section>
  );
}

export default function BenchPage() {
  const [data, setData] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.bench().then(setData).catch((e) => setError(String(e)));
  }, []);
  const vex = data?.vex_bench as VexSummary | undefined;
  const history = (data?.vex_history as { tag: string; date: string; change: string; accuracy: number; f1: number }[] | undefined) ?? [];
  const scenarios = data?.scenarios as { rows: { id: string; title: string; passed: boolean; checks: { name: string; ok: boolean }[] }[]; passed: number; total: number } | undefined;
  const training = data?.vex_training as Training | undefined;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="eyebrow">Evaluation</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">How often Vera is right.</h1>
        <p className="mt-3 max-w-[76ch] text-sm leading-relaxed text-muted">
          VEX-Bench (Shi et al., EMNLP 2026, MIT licence) gives 75 real repositories, each with a CVE in one of its dependencies, labelled by five
          security experts: exploitable or not, and why. Version matching flags every one of them. Vera has to read the code.
        </p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {!vex && !error && <p className="text-sm text-muted">{data ? "No benchmark run has been published yet." : "Loading."}</p>}
      {vex && (
        <>
          <section tabIndex={0} aria-labelledby="status-table" className="panel overflow-x-auto p-5">
            <h2 id="status-table" className="eyebrow">Status: affected or not ({vex.subset}, {vex.cases.length} cases)</h2>
            <table className="mt-3 w-full min-w-[560px] text-sm">
              <thead className="text-left text-xs text-faint">
                <tr>
                  <th className="py-2 font-medium">Method</th>
                  <th className="font-medium">Accuracy</th>
                  <th className="font-medium">Precision</th>
                  <th className="font-medium">Recall</th>
                  <th className="font-medium">F1</th>
                </tr>
              </thead>
              <tbody className="tabular divide-y divide-line">
                <tr className="font-medium">
                  <td className="py-2">Guard Desk (Vera, free models)</td>
                  <td>{pct(vex.ours.status.accuracy)}</td>
                  <td>{pct(vex.ours.status.precision)}</td>
                  <td>{pct(vex.ours.status.recall)}</td>
                  <td>{pct(vex.ours.status.f1)}</td>
                </tr>
                {Object.entries(vex.baselines).map(([k, m]) => (
                  <tr key={k} className="text-muted">
                    <td className="py-2">{k}{m.note ? <span className="block text-xs text-faint">{m.note}</span> : null}</td>
                    <td>{pct(m.accuracy)}</td>
                    <td>{pct(m.precision)}</td>
                    <td>{pct(m.recall)}</td>
                    <td>{pct(m.f1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-3 text-xs text-faint">
              For reference, the paper&apos;s frontier agents score status F1 of{" "}
              {Object.entries(vex.paper_agents).map(([k, v], i, all) => `${k} ${pct(v.f1)}${i < all.length - 1 ? ", " : ""}`)} on all 75 cases.
              Justification: accuracy {pct(vex.ours.justification.accuracy)}, macro-F1 {pct(vex.ours.justification.macro_f1)}. Citations that check
              out: {pct(vex.ours.citation_validity_mean)}. Runs without a verdict: {vex.ours.failed_runs}.
            </p>
          </section>
          {history.length > 1 && (
            <section className="panel p-5" aria-labelledby="history">
              <h2 id="history" className="eyebrow">How it improved</h2>
              <ol className="mt-3 flex flex-col divide-y divide-line">
                {history.map((h) => (
                  <li key={h.tag} className="grid gap-1 py-3 text-sm sm:grid-cols-[110px_1fr_auto] sm:gap-4">
                    <span className="flex flex-col font-mono text-xs text-faint">
                      <span className="text-fg">{h.tag}</span>
                      <span className="whitespace-nowrap">{h.date}</span>
                    </span>
                    <span className="leading-relaxed text-muted">{h.change}</span>
                    <span className="tabular whitespace-nowrap font-medium">
                      {pct(h.accuracy)} right · F1 {pct(h.f1)}
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          )}
          {training && <TrainingSection t={training} />}
          {scenarios && (
        <section id="scenarios" className="panel p-5">
          <h2 className="eyebrow">Scenarios ({scenarios.passed} of {scenarios.total} passed)</h2>
          <ul className="mt-3 flex flex-col divide-y divide-line">
            {scenarios.rows.map((r) => (
              <li key={r.id} className="py-2.5 text-sm">
                <p><span className="font-medium">{r.passed ? "Pass" : "Fail"}</span> · {r.title}</p>
                <p className="mt-1 text-xs text-muted">{r.checks.map((c) => `${c.ok ? "ok" : "no"}: ${c.name}`).join(" · ")}</p>
              </li>
            ))}
          </ul>
        </section>
          )}
          <section tabIndex={0} aria-labelledby="every-case" className="panel overflow-x-auto p-5">
            <h2 id="every-case" className="eyebrow">Every case</h2>
            <table className="mt-3 w-full min-w-[640px] text-sm">
              <thead className="text-left text-xs text-faint">
                <tr>
                  <th className="py-2 font-medium">Case</th>
                  <th className="font-medium">Experts</th>
                  <th className="font-medium">Vera</th>
                  <th className="font-medium">Seconds</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {vex.cases.map((c) => {
                  const right = c.pred_status === c.gold_status;
                  return (
                    <tr key={c.task_id}>
                      <td className="py-2 font-mono text-xs">{c.task_id}</td>
                      <td className="text-xs text-muted">{c.gold_status.replace("_", " ")}: {justificationText(c.gold_category)}</td>
                      <td className="text-xs">
                        <span className={right ? "" : "font-medium"}>{right ? "right" : "wrong"}</span>
                        <span className="text-muted"> · {c.pred_status ? `${c.pred_status.replace("_", " ")}: ${justificationText(c.pred_category ?? "")}` : "no verdict"}</span>
                      </td>
                      <td className="tabular text-xs text-muted">{c.seconds ?? "-"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>
        </>
      )}
      {!vex && scenarios && (
        <section id="scenarios" className="panel p-5">
          <h2 className="eyebrow">Scenarios ({scenarios.passed} of {scenarios.total} passed)</h2>
          <ul className="mt-3 flex flex-col divide-y divide-line">
            {scenarios.rows.map((r) => (
              <li key={r.id} className="py-2.5 text-sm">
                <p><span className="font-medium">{r.passed ? "Pass" : "Fail"}</span> · {r.title}</p>
                <p className="mt-1 text-xs text-muted">{r.checks.map((c) => `${c.ok ? "ok" : "no"}: ${c.name}`).join(" · ")}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
