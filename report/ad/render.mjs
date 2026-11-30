// Renders the ad: serves the repository locally, opens studio.html in Chromium with the real
// numbers and voice timings, and saves what the page records (canvas + synthesised music + the
// agents' voices) to guard-desk-ad.webm.
//
//   node render.mjs              (record the ad)
//   node render.mjs preview 3 12 30   (still frames at those seconds, to check the layout)
import { createRequire } from "node:module";
import { appendFileSync, createReadStream, existsSync, readFileSync, statSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const ROOT = path.join(here, "..", "..");
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const API = process.env.API ?? "https://guard-desk-api.vercel.app";

// ---------- a small static server (with byte ranges, so the videos can seek) ----------
const TYPES = { ".html": "text/html", ".webm": "video/webm", ".wav": "audio/wav", ".json": "application/json", ".js": "text/javascript" };
const server = http.createServer((req, res) => {
  const rel = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = path.join(ROOT, rel);
  if (!file.startsWith(ROOT) || !existsSync(file) || statSync(file).isDirectory()) {
    res.writeHead(404).end();
    return;
  }
  const size = statSync(file).size;
  const type = TYPES[path.extname(file)] ?? "application/octet-stream";
  const range = req.headers.range?.match(/bytes=(\d*)-(\d*)/);
  if (range) {
    const start = range[1] ? Number(range[1]) : 0;
    const end = range[2] ? Number(range[2]) : size - 1;
    res.writeHead(206, { "Content-Type": type, "Content-Range": `bytes ${start}-${end}/${size}`, "Accept-Ranges": "bytes", "Content-Length": end - start + 1 });
    createReadStream(file, { start, end }).pipe(res);
  } else {
    res.writeHead(200, { "Content-Type": type, "Content-Length": size, "Accept-Ranges": "bytes" });
    createReadStream(file).pipe(res);
  }
});
await new Promise((r) => server.listen(4777, "127.0.0.1", r));

// ---------- what the ad says: real numbers and real voice lines ----------
const clips = JSON.parse(readFileSync(path.join(here, "footage", "clips.json"), "utf8"));
const seg = JSON.parse(readFileSync(path.join(here, "segments.json"), "utf8"));
const vex = JSON.parse(readFileSync(path.join(ROOT, "results", "vex_bench.json"), "utf8"));
const scen = JSON.parse(readFileSync(path.join(ROOT, "results", "scenarios.json"), "utf8"));
const floor = await (await fetch(`${API}/api/floor`)).json();
const pick = (who, firstIdx, lastIdx = firstIdx) => {
  const s = seg[who];
  return { from: s[firstIdx].start, to: s[lastIdx].end, text: s.slice(firstIdx, lastIdx + 1).map((x) => x.text).join(" ") };
};
const chosen = {
  warden_hi: ["warden", pick("warden", 0, 1)],
  trace_panic: ["trace", pick("trace", 1, 2)],
  trace_cite: ["trace", pick("trace", 4)],
  mend_retry: ["mend", pick("mend", 4)],
  herald_yes: ["herald", pick("herald", 1)],
};
const config = {
  clips,
  voices: Object.fromEntries(Object.entries(chosen).map(([k, [, v]]) => [k, [v.from, v.to]])),
  lines: Object.fromEntries(Object.values(chosen).map(([who, v]) => [`${who}:${v.from}`, v.text.replace(/^and /, "")])),
  numbers: {
    alerts: floor.posture.unchecked ?? floor.posture.open,
    accuracy: vex.ours.status.accuracy,
    baseline: vex.baselines["Version matching (Dependabot-style), same tasks"].accuracy,
    scenarios_passed: scen.passed,
    scenarios_total: scen.total,
  },
};
console.log("numbers:", config.numbers);

const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
const page = await browser.newPage({ viewport: { width: 1000, height: 600 } });
await page.addInitScript((c) => (window.__CONFIG = c), config);

if (process.argv[2] === "preview") {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.addStyleTag({ content: "" }).catch(() => {});
  await page.goto("http://127.0.0.1:4777/report/ad/studio.html", { waitUntil: "networkidle" });
  await page.addStyleTag({ content: "canvas{width:1920px!important;height:1080px!important}" });
  await page.evaluate(() => document.fonts.ready);
  for (const t of process.argv.slice(3).map(Number)) {
    await page.evaluate((t) => window.__frame(t), t);
    await page.locator("canvas").screenshot({ path: path.join(here, "preview", `t${String(t).padStart(3, "0")}.png`) });
  }
  console.log("total seconds:", await page.evaluate(() => window.__total()));
} else {
  let out = null;
  await page.exposeFunction("saveChunk", (b64) => appendFileSync(out, Buffer.from(b64, "base64")));
  await page.goto("http://127.0.0.1:4777/report/ad/studio.html", { waitUntil: "networkidle" });
  const mime = await page.evaluate(() => window.__mime());
  out = path.join(here, `guard-desk-ad.${mime.startsWith("video/mp4") ? "mp4" : "webm"}`);
  writeFileSync(out, "");
  console.log("format:", mime);
  const total = await page.evaluate(() => window.__total());
  console.log(`recording ${total.toFixed(1)} s ...`);
  await page.evaluate(() => window.__start());
  await page.waitForFunction(() => window.__done === true, null, { timeout: (total + 120) * 1000, polling: 1000 });
  await new Promise((r) => setTimeout(r, 1500));
  console.log("saved", out, (statSync(out).size / 1e6).toFixed(1), "MB");
}
await browser.close();
server.close();
