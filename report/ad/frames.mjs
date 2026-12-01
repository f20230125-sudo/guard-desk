// Renders the ad's footage as crisp 60 fps frame sequences from the live site. Every animation
// on the page is paused and stepped to an exact time for each frame, and scrolling and the
// room's tilt follow smooth curves, so nothing depends on how fast the machine records.
// Writes frames/<clip>/00000.jpg ... and frames/clips.json.
//
//   node frames.mjs [clips...]           FIX_THREAD=th-... for the fix clip
import { createRequire } from "node:module";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const SITE = process.env.SITE ?? "https://guard-desk.vercel.app";
const API = process.env.API ?? "https://guard-desk-api.vercel.app";
const FPS = 60;
const W = 1600;
const H = 900;
const OUT = path.join(here, "frames");
const getJson = async (u) => (await fetch(u)).json();
const smooth = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * x * (x * (x * 6 - 15) + 10)); // smootherstep
const lerp = (a, b, k) => a + (b - a) * k;
// a value that moves from a to b between seconds t0 and t1
const move = (t, t0, t1, a, b) => lerp(a, b, smooth((t - t0) / (t1 - t0)));
// the live take's scroll ease (cubic in-out), for the re-shot demo stretches
const cubic = (k) => (k <= 0 ? 0 : k >= 1 ? 1 : k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
const moveCubic = (t, t0, t1, a, b) => lerp(a, b, cubic((t - t0) / (t1 - t0)));

async function bestCase() {
  const cases = await getJson(`${API}/api/cases`);
  const q = (c) => {
    const v = c.verdict ?? {};
    return (v.citation_validity === 1 ? 10 : 0) + (v.claims ?? []).filter((x) => x.supported).length - (v.open_questions?.length ?? 0) * 5 - (v._unresolved ? 20 : 0);
  };
  return cases.filter((c) => c.verdict?.claims?.length).sort((a, b) => q(b) - q(a))[0].id;
}
async function bigRun() {
  const runs = await getJson(`${API}/api/runs?limit=40`);
  return (runs.find((x) => x.kind === "goal" && (x.counts?.model_calls ?? 0) > 10) ?? runs[0]).id;
}

// Each clip: where to go, how long, and the camera (scroll, tilt, actions) as functions of time.
const CLIPS = {
  floor: { url: async () => "/", dur: 10, scroll: (t) => move(t, 1.2, 7.5, 0, 520) },
  live: {
    url: async () => "/live",
    dur: 11,
    scroll: (t) => move(t, 0.8, 3.0, 0, 330),
    tilt: (t) => ({ x: move(t, 3.2, 9.5, 0, -2.2), y: move(t, 3.2, 6.2, 0, -3.5) + move(t, 6.2, 9.8, 0, 7) }),
    at: { 7.5: "open-vera" },
  },
  brief: { url: async () => "/brief", dur: 8, scroll: (t, page) => move(t, 1.0, 5.0, 0, page.archY ?? 900) },
  case: { url: async () => `/cases/${await bestCase()}`, dur: 10, scroll: (t) => move(t, 1.2, 9.0, 0, 1100) },
  run: { url: async () => `/runs/${await bigRun()}`, dur: 9, scroll: (t) => move(t, 1.0, 8.4, 0, 1500) },
  bench: { url: async () => "/bench", dur: 9, scroll: (t, page) => move(t, 1.4, 6.4, 0, page.scenY ?? 800) },
  // The long demo's calm stretches, re-shot frame by frame: the live screencast delivered them
  // unevenly (about 25 frames a second, irregular). Times are seconds after the take's mark for
  // that page; the scroll timings were measured by matching the take's frames. DEMO_CASE names the case.
  "demo-live": { url: async () => "/live", dur: 4.6 },
  "demo-room": { url: async () => `/fix/${process.env.FIX_THREAD}`, dur: 8.8, scroll: () => 260 },
  // timings: DEMO_SCROLLS=fixed for takes made by the refresh-paced recorder (case: 2.5 s wait, then
  // 5 s to 900; floor: 3 s wait, then 3 s to 450); otherwise the 1 Dec 09:33 take's measured ones
  "demo-case": {
    url: async () => `/cases/${process.env.DEMO_CASE}`,
    dur: 11.4,
    scroll: (t) => (process.env.DEMO_SCROLLS === "fixed" ? moveCubic(t, 2.55, 7.55, 0, 900) : moveCubic(t, 3.2, 11.2, 0, 900)),
  },
  "demo-floor": {
    url: async () => "/",
    dur: 12.2,
    scroll: (t) => (process.env.DEMO_SCROLLS === "fixed" ? moveCubic(t, 3.05, 6.05, 0, 450) : moveCubic(t, 3.45, 8.4, 0, 450)),
  },
  fix: {
    url: async () => `/fix/${process.env.FIX_THREAD}`,
    dur: 11,
    scroll: (t) => move(t, 2.2, 4.8, 0, 300) + move(t, 7.4, 10.4, 0, 700),
  },
};

const wanted = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(CLIPS).filter((n) => !n.startsWith("demo-") && (n !== "fix" || process.env.FIX_THREAD));
const metaPath = path.join(OUT, "clips.json");
mkdirSync(OUT, { recursive: true });
const meta = existsSync(metaPath) ? JSON.parse(readFileSync(metaPath, "utf8")) : {};
// the GPU, so the 3D room renders quickly (software rendering works too, only slower)
const browser = await chromium.launch({ args: ["--use-angle=d3d11", "--ignore-gpu-blocklist"] });

for (const name of wanted) {
  const clip = CLIPS[name];
  const dir = path.join(OUT, name);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  // 1.5x pixels, so the ad can zoom in and still scale the picture down, never up
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1.5, colorScheme: "dark" });
  await page.addInitScript(() => {
    try {
      localStorage.setItem("guard-voices", "dismissed");
      localStorage.setItem("guard-intro-dismissed", "1");
    } catch {
      /* ignore */
    }
  });
  await page.goto(SITE + (await clip.url()), { waitUntil: "networkidle" });
  // Transitions are animations too; the room's tilt is set directly, so no easing is needed.
  await page.addStyleTag({ content: "html{scroll-behavior:auto!important}.room-svg{transition:none!important}" });
  await page.waitForTimeout(2500); // data loads, counters finish
  const marks = await page.evaluate(() => {
    const top = (el) => (el ? el.getBoundingClientRect().top + window.scrollY - 90 : null);
    const arch = [...document.querySelectorAll("h2,p")].find((e) => /architecture/i.test(e.textContent ?? ""));
    return { archY: top(arch), scenY: top(document.getElementById("scenarios")) };
  });
  const frames = Math.round(clip.dur * FPS);
  const done = new Set();
  const t0 = Date.now();
  for (let i = 0; i < frames; i++) {
    const t = i / FPS;
    for (const [at, action] of Object.entries(clip.at ?? {})) {
      if (t >= Number(at) && !done.has(at)) {
        done.add(at);
        if (action === "open-vera") {
          const el = page.getByRole("button", { name: /^Vera,/ });
          if (await el.count()) {
            await el.first().focus();
            await page.keyboard.press("Enter");
          }
        }
      }
    }
    const tilt = clip.tilt ? clip.tilt(t) : null;
    await page.evaluate(
      ({ ms, y, tilt }) => {
        for (const a of document.getAnimations()) {
          a.pause();
          a.currentTime = ms;
        }
        window.scrollTo(0, y);
        const svg = document.querySelector(".room-svg");
        if (svg && tilt) svg.style.transform = `rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)`;
        // the 3D room keeps its own clock: step it to the same time and draw this frame
        window.__guardTime = 10000 + ms;
        if (tilt) window.__guardRoomTilt = { x: tilt.x * -0.006, y: tilt.y * 0.012 };
        window.__guardRoomRender?.();
      },
      { ms: t * 1000, y: clip.scroll ? clip.scroll(t, marks) : 0, tilt },
    );
    await page.screenshot({ path: path.join(dir, `${String(i).padStart(5, "0")}.jpg`), type: "jpeg", quality: 92 });
  }
  await page.close();
  meta[name] = { dir: name, frames, fps: FPS, width: W * 1.5, height: H * 1.5, ...(name.startsWith("demo-") ? { take: process.env.DEMO_TAKE } : {}) };
  console.log(name, frames, "frames in", ((Date.now() - t0) / 1000).toFixed(0), "s");
  writeFileSync(metaPath, JSON.stringify(meta, null, 1));
}
await browser.close();
