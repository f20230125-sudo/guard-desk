// Records a real one-click fix from start to finish, in real time, for the long demo.
// Chrome's screencast sends a frame each time the page repaints (up to 60 a second), with its
// own timestamp; the edit (demo.mjs) later speeds up the quiet parts and keeps the key moments.
// Only the browser page is recorded, never the desktop.
//
//   node live-capture.mjs <repo>      -> takes/<stamp>/frames/*.jpg, frames.json, marks.json, take.json
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const SITE = process.env.SITE ?? "https://guard-desk.vercel.app";
const API = process.env.API ?? "https://guard-desk-api.vercel.app";
const repo = process.argv[2];
if (!repo) throw new Error("usage: node live-capture.mjs <repo>");
const stamp = new Date().toISOString().replace(/[:.]/g, "-");
const DIR = path.join(here, "takes", stamp);
const FR = path.join(DIR, "frames");
mkdirSync(FR, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// the GPU draws the 3D room: in software it managed about 7 frames a second during a run
// OWNER=1: a visible window opens on Setup and waits for Uzair to type the passcode himself
// (owners are not held to the visitors' three runs a day); nothing is recorded until then.
const OWNER = process.env.OWNER === "1";
const browser = await chromium.launch({ headless: !OWNER, args: ["--use-angle=d3d11", "--ignore-gpu-blocklist"] });
const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1.5, colorScheme: "dark" });
await page.addInitScript(() => {
  try {
    localStorage.setItem("guard-voices", "dismissed");
    localStorage.setItem("guard-intro-dismissed", "1");
  } catch {
    /* ignore */
  }
});
const cdp = await page.context().newCDPSession(page);
const frames = [];
const marks = [];
let t0 = null;
const mark = (label) => {
  const t = (Date.now() - (t0 ?? Date.now())) / 1000;
  marks.push({ t, label });
  console.log(`${t.toFixed(1)}s  ${label}`);
};
const writes = [];
cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
  if (t0 === null) t0 = Date.now();
  // acknowledge first, so Chrome sends the next frame while this one is saved
  cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
  const file = `${String(frames.length).padStart(6, "0")}.jpg`;
  frames.push({ file, ts: metadata.timestamp });
  writes.push(writeFile(path.join(FR, file), Buffer.from(data, "base64")));
});
if (OWNER) {
  await page.goto(SITE + "/setup", { waitUntil: "networkidle" });
  console.log("WAITING: type the owner passcode in the Guard Desk window that just opened");
  const until = Date.now() + 10 * 60 * 1000;
  for (;;) {
    const owner = await page
      .evaluate(() => fetch("/api/floor", { credentials: "include" }).then((r) => r.json()).then((d) => d.owner === true))
      .catch(() => false);
    if (owner) break;
    if (Date.now() > until) throw new Error("not signed in after 10 minutes");
    await sleep(2000);
  }
  console.log("signed in as owner; recording starts");
}
await page.goto(SITE + "/live", { waitUntil: "networkidle" });
await cdp.send("Page.startScreencast", { format: "jpeg", quality: 88, maxWidth: 2400, maxHeight: 1350, everyNthFrame: 1 });
await sleep(1500);
mark("live page");
await sleep(3500);

// smooth scrolling, one step per screen refresh inside the page (not one per round trip from
// here, which gave about 25 uneven steps a second)
async function scrollTo(y, ms = 1800) {
  await page.evaluate(
    ({ y, ms }) =>
      new Promise((done) => {
        const from = window.scrollY;
        const start = performance.now();
        const step = (now) => {
          const k = Math.min(1, (now - start) / ms);
          const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
          window.scrollTo(0, from + (y - from) * e);
          if (k < 1) requestAnimationFrame(step);
          else done();
        };
        requestAnimationFrame(step);
      }),
    { y, ms },
  );
}

// 1. pick the repository, the way a visitor would
await scrollTo(await page.evaluate(() => document.getElementById("fix").getBoundingClientRect().top + window.scrollY - 120), 2200);
mark("fix section");
await sleep(1200);
await page.getByRole("button", { name: /fix a repo/i }).click();
mark("clicked Fix a repo");
await sleep(1200);
const search = page.locator("#repo-search");
for (const ch of repo) {
  await search.type(ch);
  await sleep(90);
}
await sleep(900);
await page.getByRole("button", { name: new RegExp(`^${repo}`) }).first().click();
await page.waitForURL(/\/fix\//);
const thread = new URL(page.url()).pathname.split("/").pop();
mark(`fix page ${thread}`);

// 2. follow the run until it finishes or waits for approval
const t1 = Date.now();
let lastScroll = 0;
let phase = 0;
while (Date.now() - t1 < 12 * 60 * 1000) {
  await sleep(1000);
  const head = await page.locator("#result").textContent().catch(() => "");
  if (/The result|Waiting for Uzair/.test(head ?? "")) {
    mark(`run ${head.trim()}`);
    break;
  }
  // every so often look at the step-by-step log, then back to the room
  const since = (Date.now() - t1) / 1000;
  if (since - lastScroll > 35) {
    lastScroll = since;
    phase += 1;
    if (phase % 2) {
      await scrollTo(await page.evaluate(() => document.getElementById("log").getBoundingClientRect().top + window.scrollY - 100), 2000);
      mark("log");
    } else {
      await scrollTo(260, 2000);
      mark("room");
    }
  }
}
await sleep(2500);
await scrollTo(await page.evaluate(() => document.getElementById("result").getBoundingClientRect().top + window.scrollY - 120), 2200);
mark("result");
await sleep(5000);

// 3. one of the verdicts, with its evidence
const ev = await (await fetch(`${API}/api/events?thread=${thread}&limit=500`)).json();
const verdict = ev.find((e) => e.kind === "verdict" && e.case_id);
if (verdict) {
  await page.goto(`${SITE}/cases/${verdict.case_id}`, { waitUntil: "networkidle" });
  mark(`case ${verdict.case_id}`);
  await sleep(2500);
  await scrollTo(900, 5000);
  await sleep(2500);
}
// 4. the Floor, where anything that would reach GitHub waits
await page.goto(SITE + "/", { waitUntil: "networkidle" });
mark("floor");
await sleep(3000);
await scrollTo(450, 3000);
await sleep(3000);
mark("end");

await cdp.send("Page.stopScreencast");
await Promise.all(writes);
await browser.close();
writeFileSync(path.join(DIR, "frames.json"), JSON.stringify(frames));
writeFileSync(path.join(DIR, "marks.json"), JSON.stringify(marks, null, 1));
writeFileSync(path.join(DIR, "take.json"), JSON.stringify({ repo, thread, started: new Date(t0).toISOString(), frames: frames.length }, null, 1));
console.log("take saved:", DIR, frames.length, "frames");
