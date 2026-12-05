// Builds report/Guard-Desk-Report.pdf from src/ (HTML + CSS) with Playwright's Chromium.
// Numbers come from ../results (the same files the site's Bench page reads), so the report
// and the site cannot disagree. Screenshots are taken from the live site.
//
//   node build.mjs            (set SHOTS=0 to reuse existing screenshots)
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, readdirSync, mkdirSync, existsSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const ROOT = path.join(here, "..");
const OUT = path.join(here, "Guard-Desk-Report.pdf");
const BUILD = path.join(here, "build");
const IMG = path.join(BUILD, "img");
mkdirSync(IMG, { recursive: true });
const PYTHON = process.env.PY ?? path.join(ROOT, ".venv", "Scripts", "python.exe");
const SITE = process.env.SITE ?? "https://guard-desk.vercel.app";

const pct = (x) => (x == null ? "n/a" : `${(x * 100).toFixed(1)}%`);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const readJson = (p) => (existsSync(p) ? JSON.parse(readFileSync(p, "utf8")) : null);

const vex = readJson(path.join(ROOT, "results", "vex_bench.json"));
const scen = readJson(path.join(ROOT, "results", "scenarios.json"));
const history = readJson(path.join(ROOT, "results", "vex_history.json")) ?? [];

const train = readJson(path.join(ROOT, "results", "vex_training.json"));
const tRun = (r) => (r && !r.pending ? r : null);
const trainRow = (r, fallback) => {
  const x = tRun(r);
  if (!x) return `<tr><td>${esc(fallback)}</td><td colspan="5">not run yet</td></tr>`;
  const go = x.by_language?.go, java = x.by_language?.java;
  return `<tr><td>${esc(x.label)}${x.complete === false ? ` (${x.n} of ${train.split.test} cases)` : ""}</td><td>${pct(x.status?.accuracy)}</td><td>${pct(x.status?.f1)}</td><td>${pct(x.justification_accuracy)}</td><td>${pct(go?.accuracy)}</td><td>${pct(java?.accuracy)}</td></tr>`;
};
const paired = train?.test?.paired_before_after;
const trainTokens = {
  "train.test": train?.split?.test ?? "n/a",
  "train.dev": train ? train.split.dev - 20 : "n/a",
  "train.lessons": train?.lessons?.count ?? "n/a",
  "train.mistakes": train?.lessons?.from_mistakes ?? "n/a",
  "train.analyses": train?.lessons?.failure_analyses_written ?? "n/a",
  "train.table": train
    ? `<table><tr><th>On the ${train.split.test} held-out cases</th><th>Right</th><th>F1</th><th>Reason right</th><th>Go (${train.split.test_by_language.go})</th><th>Java (${train.split.test_by_language.java})</th></tr>` +
      `<tr><td>Version matching (flags everything)</td><td>${pct(train.test.version_matching.accuracy)}</td><td>${pct(train.test.version_matching.f1)}</td><td>-</td><td>-</td><td>-</td></tr>` +
      trainRow(train.test.before, "v3, before training") +
      (tRun(train.test.before_same_cases) ? trainRow(train.test.before_same_cases, "") : "") +
      trainRow(train.test.after, "v5, after training") +
      (tRun(train.test.after_without_lessons) ? trainRow(train.test.after_without_lessons, "") : "") +
      `</table>`
    : "<p>(The training results are not in yet.)</p>",
  "train.paired": (() => {
    const parts = train?.test?.after?.parts;
    const same = train?.test?.paired_same_model;
    const short = (m) => (m || "another model").replace("gemini-", "Gemini ").replace("-flash-lite", " Flash-Lite");
    const a = tRun(train?.test?.after);
    if (a && a.complete === false && same && paired) {
      const p1 = parts?.[0], rest = (parts ?? []).slice(1).filter((r) => r.cases);
      const how = p1 && rest.length ? ` (${p1.cases} on ${short(p1.main_model)}, the model v3 ran on, and ${rest.map((r) => `${r.cases} on ${short(r.main_model)}`).join(", ")} run alongside it to save time)` : "";
      return `The held-out run was stopped after ${a.n} of the ${train.split.test} cases${how}: each case takes about ten minutes and most of a laptop's memory, and the submission date came first. So v5 is compared with v3 on the same ${a.n} cases, not with v3's full row. Case by case, v5 got ${paired.fixed} right that v3 had wrong and ${paired.broke} wrong that v3 had right; on the ${same.cases} cases where only the code changed, ${same.fixed} and ${same.broke}. Only a few of these cases are truly affected, so F1 swings with a single case; read this as no clear change in the status and a small gain on the reason, not as a precise size.`;
    }
    if (parts && parts.length > 1 && same) {
      const [p1, ...rest] = parts;
      const more = rest.filter((r) => r.cases).map((r) => `${r.cases} on ${short(r.main_model)}`).join(", ");
      return `The free daily quota of the pinned model (${short(p1.main_model)}, the model v3 ran on) covered ${p1.cases} of the ${train.split.test} cases before the submission date; the other ${more} with the same code, so the v5 row mixes two models. The fair comparison is therefore on the ${same.cases} cases where code was the only difference: v5 got ${same.fixed} right that v3 had wrong and ${same.broke} wrong that v3 had right` +
        (paired ? ` (over all ${paired.cases} cases: ${paired.fixed} and ${paired.broke}).` : ".") +
        ` With this few cases, the difference is a direction, not a precise size.`;
    }
    return paired
      ? `Case by case on the same ${paired.cases} cases, v5 got ${paired.fixed} right that v3 had wrong and ${paired.broke} wrong that v3 had right. With this few cases, the difference is a direction, not a precise size.`
      : "";
  })(),
  "train.devline": (() => {
    const d = train?.dev_go_java, b = tRun(d?.before), a = tRun(d?.after);
    return b && a
      ? `On the ${a.n} tuning cases (studied while building, so not a fair score) v3 was right on status ${pct(b.status?.accuracy)} and on the reason ${pct(b.justification_accuracy)}; ${esc(a.label.split(",")[0])} ${pct(a.status?.accuracy)} and ${pct(a.justification_accuracy)}.`
      : "";
  })(),
  "train.cost": (() => {
    const line = (name, c) =>
      c ? `${name}: ${c.model_calls} model calls over ${c.cases_measured} cases (about ${c.calls_per_case} a case) and ${(c.tokens / 1e6).toFixed(1)} million tokens` : null;
    const parts = [line("the held-out run", tRun(train?.test?.after)?.cost), line("the tuning run", tRun(train?.dev_go_java?.after)?.cost)].filter(Boolean);
    return parts.length ? `Measured from the log of every model call, ${parts.join("; ")}. Every model is on a free tier, so the cost was $0.` : "";
  })(),
};

const base = vex?.baselines?.["Version matching (Dependabot-style), same tasks"] ?? {};
const wrong = (vex?.cases ?? []).filter((c) => c.pred_status !== c.gold_status);
const cat = (c) => (c ?? "none").replaceAll("_", " ");

const tokens = {
  date: new Date().toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }),
  "vex.n": vex?.cases?.length ?? "n/a",
  "vex.tag": vex?.tag ?? "",
  "vex.acc": pct(vex?.ours?.status?.accuracy),
  "vex.prec": pct(vex?.ours?.status?.precision),
  "vex.rec": pct(vex?.ours?.status?.recall),
  "vex.f1": pct(vex?.ours?.status?.f1),
  "vex.jacc": pct(vex?.ours?.justification?.accuracy),
  "vex.jmacro": pct(vex?.ours?.justification?.macro_f1),
  "vex.cv": pct(vex?.ours?.citation_validity_mean),
  "vex.failed": vex?.ours?.failed_runs ?? "n/a",
  "base.acc": pct(base.accuracy),
  "base.prec": pct(base.precision),
  "base.rec": pct(base.recall),
  "base.f1": pct(base.f1),
  "scen.passed": scen?.passed ?? "n/a",
  "scen.total": scen?.total ?? "n/a",
  "vex.history": history.length
    ? history.map((h) => `<b>${esc(h.tag)}</b>: ${esc(h.change)} Status accuracy ${pct(h.accuracy)}, F1 ${pct(h.f1)}.`).join(" ")
    : "",
  "vex.errors": wrong.length
    ? `Where Vera is still wrong (${wrong.length} of ${vex.cases.length}): ` +
      wrong.map((c) => `<code>${esc(c.task_id)}</code> (experts: ${esc(cat(c.gold_category))}; Vera: ${c.pred_status ? esc(cat(c.pred_category)) : "no verdict"})`).join("; ") + "."
    : "Vera matched the experts' status on every task in this run.",
  "scen.table": scen
    ? `<table><tr><th>Scenario</th><th>Result</th><th>Checks</th></tr>${scen.rows
        .map((r) => `<tr><td><b>${esc(r.id)}</b> ${esc(r.title)}</td><td>${r.passed ? "pass" : "fail"}</td><td>${(r.checks ?? []).map((c) => `${c.ok ? "&#10003;" : "&#10007;"} ${esc(c.name)}`).join("<br>")}${r.error ? `<br>error: ${esc(r.error)}` : ""}</td></tr>`)
        .join("")}</table>`
    : "<p><i>The scenario suite results are added when the suite has run.</i></p>",
  effort: vex
    ? `On VEX-Bench a task took a median of ${median(vex.cases.map((c) => c.seconds).filter(Boolean))} seconds and ${median(vex.cases.map((c) => c.steps).filter(Boolean))} agent steps on free models. The whole desk runs on free tiers: no task in this report cost money.`
    : "",
  ...trainTokens,
};

function median(a) {
  if (!a.length) return "n/a";
  const s = [...a].sort((x, y) => x - y);
  return s[Math.floor(s.length / 2)];
}

// The architecture diagram, in print colours.
tokens.diagram = `<svg viewBox="0 0 860 330" style="width:100%" xmlns="http://www.w3.org/2000/svg"><defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 10 5 0 10z" fill="#566074"/></marker></defs>
<g font-family="Segoe UI, sans-serif" font-size="13" fill="#1b1f2a">
<rect x="20" y="20" width="150" height="56" rx="14" fill="#fff" stroke="#9aa3b5"/><text x="95" y="44" text-anchor="middle" font-weight="600">Owner</text><text x="95" y="62" text-anchor="middle" fill="#566074" font-size="11">goal, answers, approvals</text>
<rect x="250" y="20" width="200" height="56" rx="14" fill="#fff" stroke="#6a4fd1" stroke-width="2"/><text x="350" y="44" text-anchor="middle" font-weight="600">Warden</text><text x="350" y="62" text-anchor="middle" fill="#566074" font-size="11">orders, plan, validate, replan</text>
<rect x="530" y="20" width="310" height="56" rx="14" fill="#fff" stroke="#9aa3b5"/><text x="685" y="44" text-anchor="middle" font-weight="600">LangGraph + Postgres checkpoints</text><text x="685" y="62" text-anchor="middle" fill="#566074" font-size="11">dispatch, monitor, interrupts, resume</text>
${[["Scout", "sweep, triage", "#2f5fd0", 20], ["Vera", "verdict + judge review", "#a15c07", 235], ["Mend", "upgrade + CI", "#0b7a85", 450], ["Iris", "PR or VEX", "#a8407f", 665]]
  .map(([n, s, c, x]) => `<rect x="${x}" y="140" width="175" height="56" rx="14" fill="#fff" stroke="${c}" stroke-width="2"/><text x="${x + 87}" y="164" text-anchor="middle" font-weight="600">${n}</text><text x="${x + 87}" y="182" text-anchor="middle" fill="#566074" font-size="11">${s}</text>`)
  .join("")}
<rect x="20" y="255" width="390" height="56" rx="14" fill="#fff" stroke="#9aa3b5"/><text x="215" y="279" text-anchor="middle" font-weight="600">Tools</text><text x="215" y="297" text-anchor="middle" fill="#566074" font-size="11">OSV, GHSA, EPSS, NVD, registries, code search, govulncheck, CVSS, CI</text>
<rect x="450" y="255" width="390" height="56" rx="14" fill="#fff" stroke="#9aa3b5"/><text x="645" y="279" text-anchor="middle" font-weight="600">Retrieval (Qdrant hybrid) + citation check</text><text x="645" y="297" text-anchor="middle" fill="#566074" font-size="11">CWE, OpenVEX, OWASP, advisory, fix diff, code, lessons</text></g>
<g stroke="#566074" stroke-width="1.5" fill="none"><path d="M170 48h76" marker-end="url(#a)"/><path d="M450 48h76" marker-end="url(#a)"/><path d="M350 76v30H107v30" marker-end="url(#a)"/><path d="M350 106h-28v30" marker-end="url(#a)"/><path d="M350 106h187v30" marker-end="url(#a)"/><path d="M350 106h402v30" marker-end="url(#a)"/><path d="M195 196v55" marker-end="url(#a)"/><path d="M322 196v55" marker-end="url(#a)"/><path d="M537 196v55" marker-end="url(#a)"/><path d="M752 140V98H95V80" stroke-dasharray="5 4" marker-end="url(#a)"/></g>
<text x="430" y="94" font-size="11" fill="#566074" font-family="Segoe UI, sans-serif">every write waits for the owner</text></svg>`;

// A real trace, exported from the database by trace.py.
const TRACES = path.join(here, "traces");
const traceFile = (name) => (existsSync(path.join(TRACES, name)) ? esc(readFileSync(path.join(TRACES, name), "utf8")) : "(run: python report/trace.py)");
tokens.trace_excerpt = traceFile("trace.txt");
tokens.trace_excerpt2 = traceFile("trace-s6.txt");

// Screenshots of the live site.
const SHOTS = [
  ["floor", "/", "The Floor: five agents, the live log of every run, open cases, and anything waiting for the owner."],
  ["brief", "/brief", "The Brief page: each requirement of the assignment mapped to where it can be seen."],
  ["cases", "/cases", "Cases: one advisory meeting one repository, with Vera's verdict."],
  ["bench", "/bench", "The Bench page: VEX-Bench results against version matching, and every case."],
  ["live", "/live", "The Live page: the agents at work in their office, and what each did in the last hour, in plain words."],
];
if (process.env.SHOTS !== "0") {
  const browser = await chromium.launch();
  const tab = await browser.newPage({ viewport: { width: 1360, height: 900 }, colorScheme: "light", deviceScaleFactor: 1.5 });
  for (const [name, url] of SHOTS) {
    await tab.goto(SITE + url, { waitUntil: "networkidle" });
    await tab.addStyleTag({ content: "[aria-label='Meet the team']{display:none!important}" }).catch(() => {});
    await tab.waitForTimeout(2500);
    await tab.screenshot({ path: path.join(IMG, `${name}.png`) });
  }
  await browser.close();
}
tokens.screens = SHOTS.filter(([n]) => existsSync(path.join(IMG, `${n}.png`)))
  .map(([n, , cap], i) => `<figure class="avoid shot"><img src="img/${n}.png" style="width:100%;border:1pt solid #d8dce6;border-radius:4pt"><figcaption class="cap">Figure ${i + 2}. ${cap}</figcaption></figure>`)
  .join("");

const fill = (s) => s.replace(/\{\{([a-z0-9_.]+)\}\}/g, (m, k) => (k in tokens ? String(tokens[k]) : m));

const css = readFileSync(path.join(here, "src", "style.css"), "utf8") +
  `\ntable{width:100%;border-collapse:collapse;margin:4pt 0 8pt;font-size:8.6pt;break-inside:auto}th,td{border:0.8pt solid #d8dce6;padding:3pt 5pt;text-align:left;vertical-align:top}th{background:#f4f5f9;font-weight:600}tr{break-inside:avoid}pre.trace{font:7.4pt Consolas,monospace;background:#f4f5f9;border:1pt solid #d8dce6;border-radius:4pt;padding:6pt 8pt;white-space:pre-wrap;line-height:1.35}figure{margin:6pt 0 10pt}.shot{break-inside:avoid}`;
const cover = fill(readFileSync(path.join(here, "src", "cover.html"), "utf8"));
const parts = readdirSync(path.join(here, "src", "parts")).filter((f) => f.endsWith(".html")).sort();
const body = fill(parts.map((f) => readFileSync(path.join(here, "src", "parts", f), "utf8")).join("\n"));
const left = [...body.matchAll(/\{\{([a-z0-9_.]+)\}\}/g)].map((m) => m[1]);
if (left.length) console.warn("unfilled tokens:", [...new Set(left)].join(", "));

const strip = (s) => s.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
const headings = [...body.matchAll(/<h([12])\s+id="([^"]+)"[^>]*>([\s\S]*?)<\/h\1>/g)].map((m) => ({ level: Number(m[1]), id: m[2], title: strip(m[3]) }));

function tocHtml(pages) {
  const rows = headings.map((h) => `<li class="l${h.level}"><span class="t"><a href="#${h.id}">${h.title}</a></span><span class="dots"></span><span class="pg">${pages?.get(h.id) ?? ""}</span></li>`);
  return `<section class="toc-page"><p class="toc-title">Contents</p><ul class="toc">${rows.join("\n")}</ul></section>`;
}
const page = (pages) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Guard Desk: technical report</title><style>${css}</style></head><body>${cover}${tocHtml(pages)}${body}</body></html>`;

async function render(html, name) {
  const file = path.join(BUILD, name);
  writeFileSync(file, html, "utf8");
  const browser = await chromium.launch();
  const tab = await browser.newPage();
  await tab.goto(pathToFileURL(file).href, { waitUntil: "load" });
  await tab.evaluate(() => document.fonts.ready);
  await tab.pdf({ path: OUT, preferCSSPageSize: true, printBackground: true, outline: true, tagged: true });
  await browser.close();
}
const outline = () => JSON.parse(execFileSync(PYTHON, ["-I", path.join(here, "outline.py"), OUT], { encoding: "utf8" }));

await render(page(null), "pass1.html");
const entries = outline();
const pages = new Map();
let cursor = 0;
for (const h of headings) {
  const want = h.title;
  let found = -1;
  for (let i = cursor; i < entries.length; i++) {
    const t = entries[i].title.replace(/\s+/g, " ");
    if (t === want || t === want + want) { found = i; break; }
  }
  if (found < 0) { console.warn("no bookmark for:", want); continue; }
  pages.set(h.id, entries[found].page);
  cursor = found + 1;
}
await render(page(pages), "pass2.html");
execFileSync(PYTHON, ["-I", path.join(here, "fixoutline.py"), OUT], { stdio: "inherit" });
console.log(`built ${OUT}: ${outline().length} bookmarks`);
