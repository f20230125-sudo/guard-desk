// Renders the ad, frame by frame: serves the repository locally, opens studio.html in Chromium
// with the real numbers and voice timings, receives every encoded frame and the offline-rendered
// soundtrack, then lets FFmpeg make the final MP4 (H.264 at 60 fps, AAC audio).
//
//   node render.mjs                    (the ad: guard-desk-ad.mp4)
//   node render.mjs preview 3 12 30    (still frames at those seconds)
//   node render.mjs demo <take dir>    (the long demo from a recorded run: guard-desk-demo.mp4)
//   node render.mjs demo-preview <take dir> 5 40 90
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { createReadStream, existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { buildDemo } from "./demo-edl.mjs";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const ROOT = path.join(here, "..", "..");
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const API = process.env.API ?? "https://guard-desk-api.vercel.app";
const FFMPEG = process.env.FFMPEG ?? findFfmpeg();

function findFfmpeg() {
  const base = path.join(process.env.LOCALAPPDATA ?? "", "Microsoft", "WinGet", "Packages");
  if (existsSync(base))
    for (const d of readdirSync(base).filter((x) => x.startsWith("Gyan.FFmpeg")))
      for (const sub of readdirSync(path.join(base, d))) {
        const exe = path.join(base, d, sub, "bin", "ffmpeg.exe");
        if (existsSync(exe)) return exe;
      }
  return "ffmpeg";
}

// ---------- a small static server ----------
const TYPES = { ".html": "text/html", ".jpg": "image/jpeg", ".wav": "audio/wav", ".json": "application/json" };
const server = http.createServer((req, res) => {
  const rel = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = path.join(ROOT, rel);
  if (!file.startsWith(ROOT) || !existsSync(file) || statSync(file).isDirectory()) {
    res.writeHead(404).end();
    return;
  }
  res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] ?? "application/octet-stream", "Content-Length": statSync(file).size });
  createReadStream(file).pipe(res);
});
await new Promise((r) => server.listen(4777, "127.0.0.1", r));

// ---------- what the ad says: real numbers and real voice lines ----------
const clips = JSON.parse(readFileSync(path.join(here, "frames", "clips.json"), "utf8"));
const seg = JSON.parse(readFileSync(path.join(here, "segments.json"), "utf8"));
const vex = JSON.parse(readFileSync(path.join(ROOT, "results", "vex_bench.json"), "utf8"));
const scen = JSON.parse(readFileSync(path.join(ROOT, "results", "scenarios.json"), "utf8"));
const floor = await (await fetch(`${API}/api/floor`)).json();
const pick = (who, a, b = a) => ({ from: seg[who][a].start, to: seg[who][b].end, text: seg[who].slice(a, b + 1).map((x) => x.text).join(" ") });
const chosen = {
  warden_hi: ["warden", pick("warden", 0)],
  vera_panic: ["vera", pick("vera", 1, 3)],
  vera_cite: ["vera", pick("vera", 4, 5)],
  mend_retry: ["mend", pick("mend", 5, 6)],
  iris_yes: ["iris", pick("iris", 5, 7)],
  scout_hi: ["scout", pick("scout", 0)],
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

// the long demo: the edit comes from a recorded take and the run's own event log
const MODE = process.argv[2] ?? "";
let PAGE = "studio.html";
let OUTNAME = "guard-desk-ad.mp4";
let previewTimes = process.argv.slice(3).map(Number);
if (MODE.startsWith("demo")) {
  const takeDir = path.resolve(process.argv[3]);
  const take = JSON.parse(readFileSync(path.join(takeDir, "take.json"), "utf8"));
  const frames = JSON.parse(readFileSync(path.join(takeDir, "frames.json"), "utf8"));
  const marks = JSON.parse(readFileSync(path.join(takeDir, "marks.json"), "utf8"));
  const events = await (await fetch(`${API}/api/events?thread=${take.thread}&limit=500`)).json();
  const voiceMap = Object.fromEntries(Object.entries(chosen).map(([k, [, v]]) => [k, [v.from, v.to]]));
  const lineMap = Object.fromEntries(Object.entries(chosen).map(([k, [, v]]) => [k, v.text.replace(/^and /, "")]));
  const demo = buildDemo({ frames, marks, events, take: { ...take, dir: path.basename(takeDir), date: new Date(take.started).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) }, voices: voiceMap, lines: lineMap });
  const S0 = frames[0].ts;
  const at = (re) => marks.find((m) => re.test(m.label));
  demo.urls = [
    [0, "guard-desk.vercel.app/live"],
    [at(/^fix page/)?.t ?? 0, `guard-desk.vercel.app/fix/${take.thread}`],
    ...(at(/^case /) ? [[at(/^case /).t, `guard-desk.vercel.app/cases/${at(/^case /).label.split(" ")[1]}`]] : []),
    ...(at(/^floor/) ? [[at(/^floor/).t, "guard-desk.vercel.app"]] : []),
  ];
  // calm stretches re-shot frame by frame (frames.mjs demo-*): each starts at its mark in the take
  demo.redo = [
    // demo-live is not used: the opening must show the desk as it was before the run
    ["demo-room", /^room$/],
    ["demo-case", /^case /],
    ["demo-floor", /^floor/],
  ]
    .map(([clip, re]) => (clips[clip] && clips[clip].take === path.basename(takeDir) && at(re) ? { clip, dir: clips[clip].dir, frames: clips[clip].frames, t0: at(re).t } : null))
    .filter(Boolean);
  console.log("re-shot stretches:", demo.redo.map((r) => `${r.clip}@${r.t0.toFixed(1)}`).join(", ") || "none");
  // the run page's log <-> room scrolls (2 s, ending at the mark): the browser painted them at
  // about 18 frames a second, so the edit shows a dissolve between the two views instead
  demo.dissolves = marks.filter((m) => /^(log|room)$/.test(m.label)).map((m) => [m.t - 2.05, m.t + 0.05]);
  // and the case page's and the Floor's scrolls (fixed times after their marks, with the
  // refresh-paced recorder): the page holds, dissolves to where the scroll ends, and holds
  if (take.frames > 15000) {
    if (at(/^case /)) demo.dissolves.push([at(/^case /).t + 2.45, at(/^case /).t + 7.65]);
    if (at(/^floor/)) demo.dissolves.push([at(/^floor/).t + 2.95, at(/^floor/).t + 6.15]);
  }
  config.demo = demo;
  PAGE = "demo.html";
  OUTNAME = "guard-desk-demo.mp4";
  previewTimes = process.argv.slice(4).map(Number);
  console.log(`demo: ${demo.items.length} parts, ${demo.captions.length} captions, ${demo.total.toFixed(1)} s (source ${(frames[frames.length - 1].ts - S0).toFixed(0)} s)`);
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1000, height: 600 } });
await page.addInitScript((c) => (window.__CONFIG = c), config);

if (MODE === "preview" || MODE === "demo-preview") {
  await page.goto(`http://127.0.0.1:4777/report/ad/${PAGE}`, { waitUntil: "networkidle" });
  await page.addStyleTag({ content: "canvas{width:1920px!important;height:1080px!important}" });
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.evaluate(() => window.__fonts());
  mkdirSync(path.join(here, "preview"), { recursive: true });
  for (const t of previewTimes) {
    await page.evaluate(async (t) => {
      await window.__prepare(t);
      window.__frame(t);
    }, t);
    await page.locator("canvas").screenshot({ path: path.join(here, "preview", `t${String(t).padStart(3, "0")}.png`) });
  }
  console.log("total seconds:", await page.evaluate(() => window.__total()));
} else {
  const build = path.join(here, "build");
  mkdirSync(build, { recursive: true });
  const audioParts = [];
  const frames = [];
  let kind = null;
  let expected = 0;
  let done;
  const finished = new Promise((r) => (done = r));
  const started = Date.now();
  await page.exposeFunction("sink", (what, data, n) => {
    if (what === "audio") audioParts.push(Buffer.from(data, "base64"));
    else if (what === "begin") {
      kind = data;
      expected = n;
      console.log(`encoding ${n} frames (${kind}) ...`);
    } else if (what === "frame") frames.push({ ts: n, buf: Buffer.from(data, "base64") });
    else if (what === "progress") console.log(`  frame ${data} of ${n} (${((Date.now() - started) / 1000).toFixed(0)} s)`);
    else if (what === "end") done();
  });
  await page.goto(`http://127.0.0.1:4777/report/ad/${PAGE}`, { waitUntil: "networkidle" });
  const total = await page.evaluate(() => window.__total());
  console.log(`rendering ${total.toFixed(1)} s at 60 fps`);
  try {
    await page.evaluate(() => window.__render());
  } catch (e) {
    console.error("render failed:", e);
    process.exit(1);
  }
  await finished;
  await browser.close();
  server.close();

  // write the soundtrack and the encoded picture
  writeFileSync(path.join(build, "audio.wav"), Buffer.concat(audioParts));
  frames.sort((a, b) => a.ts - b.ts);
  let videoFile;
  if (kind === "ivf") {
    const head = Buffer.alloc(32);
    head.write("DKIF", 0);
    head.writeUInt16LE(0, 4);
    head.writeUInt16LE(32, 6);
    head.write("VP90", 8);
    head.writeUInt16LE(1920, 12);
    head.writeUInt16LE(1080, 14);
    head.writeUInt32LE(60, 16); // time base: 1/60 s
    head.writeUInt32LE(1, 20);
    head.writeUInt32LE(frames.length, 24);
    const parts = [head];
    for (const f of frames) {
      const fh = Buffer.alloc(12);
      fh.writeUInt32LE(f.buf.length, 0);
      fh.writeBigUInt64LE(BigInt(Math.round((f.ts * 60) / 1e6)), 4);
      parts.push(fh, f.buf);
    }
    videoFile = path.join(build, "video.ivf");
    writeFileSync(videoFile, Buffer.concat(parts));
  } else {
    videoFile = path.join(build, "video.h264");
    writeFileSync(videoFile, Buffer.concat(frames.map((f) => f.buf)));
  }
  console.log(`${frames.length} of ${expected} frames encoded in ${((Date.now() - started) / 1000).toFixed(0)} s`);

  // FFmpeg: the final MP4 (x264, 60 fps, AAC), web-friendly
  const out = path.join(here, OUTNAME);
  const input = kind === "ivf" ? ["-i", videoFile] : ["-f", "h264", "-r", "60", "-i", videoFile];
  execFileSync(
    FFMPEG,
    [
      "-y", "-hide_banner", "-loglevel", "error",
      ...input,
      "-i", path.join(build, "audio.wav"),
      "-map", "0:v:0", "-map", "1:a:0",
      // standard (limited) video range: full-range "yuvj" files make some players decode in software
      "-vf", "scale=out_range=tv,format=yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
      "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-profile:v", "high", "-level", "4.2", "-r", "60",
      "-c:a", "aac", "-b:a", "192k",
      "-shortest", "-movflags", "+faststart",
      out,
    ],
    { stdio: "inherit" },
  );
  console.log("saved", out, (statSync(out).size / 1e6).toFixed(1), "MB");
  process.exit(0);
}
await browser.close();
server.close();
