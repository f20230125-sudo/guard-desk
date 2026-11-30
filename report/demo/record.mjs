// Records the demo: one continuous take of the live site, as a visitor, with captions on screen.
// The centrepiece is a real one-click fix; while the team works, the take visits a case page, a
// run page and the Bench page, then returns to watch the fix finish.
//
//   node record.mjs                 (SITE=..., REPO=<repository to fix>, SKIP_FIX=1 to rehearse without spending quota)
import { createRequire } from "node:module";
import { mkdirSync, renameSync } from "node:fs";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const SITE = process.env.SITE ?? "https://guard-desk.vercel.app";
const API = process.env.API ?? "https://guard-desk-api.vercel.app";
const OUT = path.join(here, "video");
mkdirSync(OUT, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const getJson = async (url) => (await fetch(url)).json();

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1280, height: 720 },
  colorScheme: "light",
  recordVideo: { dir: OUT, size: { width: 1280, height: 720 } },
});
const page = await context.newPage();

// The caption bar survives navigations because it is added after every load.
let current = "";
async function bar() {
  await page.evaluate((text) => {
    let el = document.getElementById("demo-caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "demo-caption";
      el.style.cssText =
        "position:fixed;left:50%;bottom:22px;transform:translateX(-50%);max-width:1040px;z-index:99999;" +
        "background:rgba(17,17,19,.88);color:#fff;font:500 19px/1.45 'Segoe UI',system-ui,sans-serif;" +
        "padding:12px 20px;border-radius:12px;box-shadow:0 6px 30px rgba(0,0,0,.25);text-align:center;transition:opacity .3s";
      document.body.appendChild(el);
    }
    el.textContent = text;
    el.style.opacity = text ? "1" : "0";
  }, current);
}
page.on("load", () => bar().catch(() => {}));
async function say(text, ms = 4500) {
  current = text;
  await bar().catch(() => {});
  await sleep(ms);
}
async function go(url) {
  await page.goto(SITE + url, { waitUntil: "networkidle" });
  await page.addStyleTag({ content: "html{scroll-behavior:smooth}" }).catch(() => {});
  await sleep(800);
}
async function scrollTo(selectorOrY, ms = 1800) {
  if (typeof selectorOrY === "number") await page.evaluate((y) => window.scrollTo(0, y), selectorOrY);
  else await page.locator(selectorOrY).first().scrollIntoViewIfNeeded().catch(() => {});
  await sleep(ms);
}

// Pick the repository to fix: the one with the most open critical and high alerts.
async function pickRepo() {
  if (process.env.REPO) return process.env.REPO;
  const repos = await getJson(`${API}/api/repos`);
  const score = (r) => (r.open_by_severity.critical ?? 0) * 10 + (r.open_by_severity.high ?? 0);
  return repos.filter((r) => (r.summary?.deps ?? 0) > 0).sort((a, b) => score(b) - score(a))[0].id.split("/").pop();
}

// ---------- the take ----------
await go("/");
await say("Guard Desk: five AI agents that keep my GitHub repositories safe from vulnerable dependencies.", 5000);
await say("Scanners flag every repository with a vulnerable version installed. Most of those alerts do not matter.", 5000);
await say("These agents check whether each one really affects the code, with evidence, and fix only the real ones.", 5000);
const meet = page.getByRole("button", { name: /meet the team/i });
if (await meet.count()) {
  await meet.first().click().catch(() => {});
  await say("Each agent introduces itself (out loud on the site; the captions show what it says).", 9000);
  await page.getByRole("button", { name: /stop|skip|close/i }).first().click().catch(() => {});
}
await scrollTo(560);
await say("The Floor: each agent's state, the live log of every run, open cases, and anything waiting for my approval.", 6000);
await scrollTo(0, 600);

await go("/brief");
await say("The Brief page maps every requirement of the assignment to where it can be seen.", 5000);
await scrollTo(900);
await say("The architecture: Warden plans, Scout finds alerts, Trace checks them, Mend upgrades, Herald writes it up.", 6000);

await go("/live");
await say("The Live page: the team's office. Bubbles show what each agent is doing, from the live log.", 6000);
await scrollTo("#hour");
await say("What each agent did in the last hour, in plain words, built from the log, not by a model.", 6000);
await scrollTo("#fix");

let fixUrl = null;
if (!process.env.SKIP_FIX) {
  const repo = await pickRepo();
  await page.getByRole("button", { name: /fix a repo/i }).click();
  await sleep(1200);
  await page.locator("#repo-search").fill(repo);
  await sleep(1200);
  await say(`One click: let's give them ${repo}. Dry-run, so nothing is written to GitHub without my approval.`, 4000);
  await page.getByRole("button", { name: new RegExp(`^${repo}`) }).first().click();
  await page.waitForURL(/\/fix\//);
  fixUrl = new URL(page.url()).pathname;
  await sleep(1500);
  await say("Warden reads the request, turns it into standing orders and writes a plan.", 9000);
  await say("The heavy work then moves to a GitHub Actions worker, which continues the same run from its checkpoint.", 9000);
  await say("While they work, let's look at what an earlier run produced.", 4000);
} else {
  await say("(Rehearsal: the one-click fix is skipped.)", 2500);
}

// A case with a verdict, and its run.
const cases = await getJson(`${API}/api/cases`);
// The best-evidenced verdict: most supported claims, every citation valid, nothing left open.
const quality = (c) => {
  const v = c.verdict ?? {};
  const good = (v.claims ?? []).filter((x) => x.supported).length;
  return (v.citation_validity === 1 ? 10 : 0) + good - (v.open_questions?.length ?? 0) * 5 - (v._unresolved ? 20 : 0);
};
const judged = cases.filter((c) => c.verdict?.claims?.length).sort((a, b) => quality(b) - quality(a))[0] ?? cases[0];
await go(`/cases/${judged.id}`);
await say("A case: one advisory meeting one repository. Trace lists the advisory's trigger conditions and checks each one.", 6500);
await scrollTo(700);
await say("Every claim cites the advisory, the upstream fix, or a file and line it actually read. A checker verifies each citation.", 7000);
const runs = await getJson(`${API}/api/runs?limit=40`);
const goalRun = runs.find((r) => r.kind === "goal" && (r.counts?.model_calls ?? 0) > 10) ?? runs[0];
await go(`/runs/${goalRun.id}`);
await say("The run page shows every step: each plan version, handoff, tool call and model call, with its time and model.", 7000);
await scrollTo(1400);
await say("When a model is busy or out of quota, the router falls back to another, and the plan changes when the situation does.", 7000);

await go("/bench");
await say("Evaluation: Trace's judgement scored on VEX-Bench, 75 real cases labelled by security experts, against version matching.", 7000);
await scrollTo("#scenarios");
await say("And scenarios: changing requirements, missing information, tool and model failures, conflicting sources, prompt injection.", 7000);

if (fixUrl) {
  await go(fixUrl);
  await say("Back to the fix. The room shows who is working, and the steps tick as the team goes.", 6000);
  const deadline = Date.now() + 7 * 60 * 1000;
  let last = "";
  while (Date.now() < deadline) {
    const text = await page.locator("#result").textContent().catch(() => "");
    const done = /The result|Waiting for Uzair/.test(text ?? "");
    const step = await page.locator("ol.divide-y li").last().textContent().catch(() => "");
    if (step && step !== last) {
      last = step;
      current = `Live: ${step.replace(/\d\d:\d\d:\d\d$/, "").trim()}`;
      await bar().catch(() => {});
    }
    if (done) break;
    await sleep(3000);
  }
  await scrollTo("#result", 1500);
  await say("Done: what Trace concluded, what Mend would change, and what Herald asks me to approve. Nothing is written until I say yes.", 8000);
}
await say("Guard Desk: plan, retrieve, use tools, check itself, adapt, and ask before acting.", 5000);
await say("", 600);

const video = page.video();
await context.close();
await browser.close();
const raw = await video.path();
const name = path.join(OUT, `guard-desk-demo${process.env.SKIP_FIX ? "-rehearsal" : ""}.webm`);
renameSync(raw, name);
console.log("video:", name);
