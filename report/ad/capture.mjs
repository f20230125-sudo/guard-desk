// Records the real footage the ad uses: one silent clip per page of the live site, with smooth,
// scripted movement. Writes footage/<name>.webm and footage/clips.json (where each clip's useful
// part starts, so the ad skips the page load).
//
//   node capture.mjs [names...]        (default: all clips except "fix", which needs a fix run)
//   FIX_THREAD=th-... node capture.mjs fix
import { createRequire } from "node:module";
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const SITE = process.env.SITE ?? "https://guard-desk.vercel.app";
const API = process.env.API ?? "https://guard-desk-api.vercel.app";
const OUT = path.join(here, "footage");
mkdirSync(OUT, { recursive: true });
const W = 1600;
const H = 900;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const getJson = async (url) => (await fetch(url)).json();

async function smoothScroll(page, to, ms) {
  await page.evaluate(
    ([to, ms]) =>
      new Promise((resolve) => {
        const from = window.scrollY;
        const t0 = performance.now();
        const step = (t) => {
          const k = Math.min(1, (t - t0) / ms);
          const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
          window.scrollTo(0, from + (to - from) * e);
          if (k < 1) requestAnimationFrame(step);
          else resolve();
        };
        requestAnimationFrame(step);
      }),
    [to, ms],
  );
}
async function glide(page, from, to, ms, steps = 40) {
  for (let i = 0; i <= steps; i++) {
    const k = i / steps;
    const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    await page.mouse.move(from[0] + (to[0] - from[0]) * e, from[1] + (to[1] - from[1]) * e);
    await sleep(ms / steps);
  }
}

const CLIPS = {
  async floor(page) {
    await page.goto(SITE + "/", { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(1500);
    await smoothScroll(page, 520, 5000);
    await sleep(1500);
    return ready;
  },
  async live(page) {
    await page.goto(SITE + "/live", { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(1600); // the counters count up
    await smoothScroll(page, 330, 2200);
    await glide(page, [500, 500], [1150, 420], 2200);
    await glide(page, [1150, 420], [700, 640], 2000);
    const trace = page.getByRole("button", { name: /^Trace,/ });
    if (await trace.count()) {
      await trace.first().focus();
      await page.keyboard.press("Enter");
    }
    await sleep(3200);
    return ready;
  },
  async brief(page) {
    await page.goto(SITE + "/brief", { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(1000);
    const y = await page.evaluate(() => {
      const el = [...document.querySelectorAll("h2,p")].find((e) => /architecture/i.test(e.textContent ?? ""));
      return el ? el.getBoundingClientRect().top + window.scrollY - 90 : 900;
    });
    await smoothScroll(page, y, 3500);
    await sleep(3000);
    return ready;
  },
  async case(page) {
    const cases = await getJson(`${API}/api/cases`);
    const quality = (c) => {
      const v = c.verdict ?? {};
      return (v.citation_validity === 1 ? 10 : 0) + (v.claims ?? []).filter((x) => x.supported).length - (v.open_questions?.length ?? 0) * 5 - (v._unresolved ? 20 : 0);
    };
    const best = cases.filter((c) => c.verdict?.claims?.length).sort((a, b) => quality(b) - quality(a))[0];
    await page.goto(`${SITE}/cases/${best.id}`, { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(1200);
    await smoothScroll(page, 1100, 7000);
    await sleep(1000);
    return ready;
  },
  async run(page) {
    const runs = await getJson(`${API}/api/runs?limit=40`);
    const r = runs.find((x) => x.kind === "goal" && (x.counts?.model_calls ?? 0) > 10) ?? runs[0];
    await page.goto(`${SITE}/runs/${r.id}`, { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(1000);
    await smoothScroll(page, 1600, 7000);
    await sleep(800);
    return ready;
  },
  async bench(page) {
    await page.goto(SITE + "/bench", { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(1500);
    const y = await page.evaluate(() => {
      const el = document.getElementById("scenarios");
      return el ? el.getBoundingClientRect().top + window.scrollY - 80 : 800;
    });
    await smoothScroll(page, y, 4500);
    await sleep(2500);
    return ready;
  },
  async fix(page) {
    const thread = process.env.FIX_THREAD;
    if (!thread) throw new Error("set FIX_THREAD to a one-click fix thread");
    await page.goto(`${SITE}/fix/${thread}`, { waitUntil: "networkidle" });
    const ready = Date.now();
    await sleep(2500);
    await smoothScroll(page, 260, 2500);
    await sleep(6000);
    await smoothScroll(page, 1200, 3500);
    await sleep(2500);
    return ready;
  },
};

const wanted = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(CLIPS).filter((n) => n !== "fix");
const metaPath = path.join(OUT, "clips.json");
const meta = existsSync(metaPath) ? JSON.parse(readFileSync(metaPath, "utf8")) : {};
const browser = await chromium.launch();
for (const name of wanted) {
  const context = await browser.newContext({
    viewport: { width: W, height: H },
    colorScheme: "dark",
    recordVideo: { dir: OUT, size: { width: W, height: H } },
  });
  await context.addInitScript(() => {
    try {
      localStorage.setItem("guard-voices", "dismissed");
      localStorage.setItem("guard-intro-dismissed", "1");
    } catch {
      /* ignore */
    }
  });
  const page = await context.newPage();
  const t0 = Date.now();
  const ready = await CLIPS[name](page);
  const end = Date.now();
  const video = page.video();
  await context.close();
  const file = path.join(OUT, `${name}.webm`);
  renameSync(await video.path(), file);
  meta[name] = { file: `${name}.webm`, start: (ready - t0) / 1000, end: (end - t0) / 1000 };
  console.log(name, meta[name]);
}
await browser.close();
writeFileSync(metaPath, JSON.stringify(meta, null, 1));
