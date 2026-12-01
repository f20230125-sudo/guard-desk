// The edit of the long demo, decided from the run itself: the recorded frames, the marks the
// capture script left, and the run's own event log (when each plan, handoff and verdict happened).
// Moments that matter play in real time; the waiting in between is sped up (and labelled as
// such); chapter cards with the agents' voices introduce each part.

const KEEP_BEFORE = 1.2; // seconds of real time kept before a moment
const KEEP_AFTER = 3.2; // and after it
const GAP_OUT = 2.6; // a sped-up gap lasts about this long in the video
const MAX_SPEED = 24;

const JUST = {
  code_not_present: "the vulnerable code is not in the project",
  code_not_reachable: "the project never runs the vulnerable code",
  requires_configuration: "it needs a setting the project does not turn on",
  requires_environment: "it needs a setup the project does not have",
};

function plainCaption(e) {
  const t = e.text;
  if (e.kind === "start") return "Warden reads the request";
  if (e.kind === "plan") {
    if (t.startsWith("Replanned")) return "Warden changes the plan: " + t.replace(/^Replanned \(version \d+\) because: /, "").slice(0, 90);
    if (t.startsWith("Plan check")) return "A plan check fills a gap in the plan";
    if (t.startsWith("Plan with")) return `Warden writes the plan (${t.match(/Plan with (\d+) tasks?/)?.[1] ?? "a few"} tasks)`;
    return null;
  }
  if (e.kind === "handoff") {
    const m = t.match(/^Warden hands (\w+) of (.+) to (\w+)\.$/);
    if (m) return { sweep: "Scout checks the repository", triage: "Scout sorts the alerts", analyse: "Vera takes an alert", fix: "Mend looks for a safe upgrade", review: "Iris writes it up", report: "Warden sums up" }[m[1]] ?? null;
    const tr = t.match(/^Vera takes (\S+) on/);
    if (tr) return `Vera investigates ${tr[1]}`;
    if (t.includes("GitHub Actions worker")) return "The heavy work moves to the GitHub worker";
    return null;
  }
  if (e.kind === "verdict") {
    const v = e.data?.verdict ?? {};
    const adv = t.match(/Verdict on (\S+?):/)?.[1] ?? "";
    if (v.status === "affected") return `Verdict on ${adv}: a real problem, the code uses the vulnerable part`;
    return `Verdict on ${adv}: harmless, because ${JUST[v.justification] ?? "the risky part is never used"}`;
  }
  if (e.kind === "reflect") return t.startsWith("Accepted") || t.startsWith("Out of steps") ? "Not fully sure: flagged for a person" : "Its critic sends the answer back for more evidence";
  if (e.kind === "approval") return t.startsWith("Waiting for you") ? "Iris asks Uzair before anything is written" : null;
  if (e.kind === "done") return "Done";
  if (e.kind === "say") {
    const n = t.match(/^Checked (\d+) repositor.*?(\d+) open/);
    if (n) return "Scout checks the repository against the advisory databases";
    const s = t.match(/^(\d+) open cases: (\d+) set aside.*?(\d+) ranked/);
    if (s) return `Scout sorts ${s[1]} alerts: ${s[2]} too minor or test-only, ${s[3]} ranked`;
    if (/^(Queued|Triage by rule)/.test(t)) return "Scout picks the most urgent for Vera";
    if (t.includes("nothing to upgrade")) return "Mend: nothing to upgrade, Vera showed it is harmless";
    return null;
  }
  return null;
}

const CHAPTERS = [
  { key: "pick", title: "Pick a repository", sub: "One click on the Live page", agent: null, voice: null },
  { key: "plan", title: "Warden plans", sub: "The goal becomes orders and a plan", agent: "warden", voice: "warden_hi" },
  { key: "scout", title: "Scout finds the alerts", sub: "Every dependency against the advisory databases", agent: "scout", voice: "scout_hi" },
  { key: "vera", title: "Vera checks what matters", sub: "Reading the code, citing every line", agent: "vera", voice: "vera_panic" },
  { key: "iris", title: "Nothing reaches GitHub without a yes", sub: "Iris writes it up and asks", agent: "iris", voice: "iris_yes" },
  { key: "evidence", title: "The evidence", sub: "Every claim checked against what was read", agent: "vera", voice: "vera_cite" },
];

export function buildDemo({ frames, marks, events, take, voices, lines }) {
  const S0 = frames[0].ts;
  const L = frames[frames.length - 1].ts - S0;
  const rel = (iso) => new Date(iso).getTime() / 1000 - S0;
  const markAt = (re) => marks.find((m) => re.test(m.label))?.t;

  // the moments that matter, in source seconds
  const moments = [];
  const captions = [];
  for (const e of events) {
    const s = rel(e.at);
    if (s < 0 || s > L) continue;
    const c = plainCaption(e);
    if (!c) continue;
    moments.push(s);
    captions.push({ s, agent: e.agent, text: c });
  }
  const tFix = markAt(/^clicked Fix/) ?? 0;
  const tRun = markAt(/^fix page/) ?? tFix;
  const tEnd = markAt(/^run /) ?? L;
  const tCase = markAt(/^case /);
  const tFloor = markAt(/^floor/);

  // keep windows: the opening (picking the repository) in full, each moment, and the ending
  // a short look at the Live page (the room), then real time from the Fix section on
  const tLive = Math.max(0, markAt(/^live page/) ?? 0);
  const tSection = markAt(/^fix section/) ?? tFix - 1;
  const keep = [[tLive, tLive + 4], [Math.max(tLive, tSection - 2), tRun + 6]];
  // the take can name when the 3D room fills the frame: twelve seconds of it, in real time
  if (take?.room_at != null) keep.push([tLive + take.room_at, tLive + take.room_at + 12]);
  for (const s of moments) keep.push([s - KEEP_BEFORE, s + KEEP_AFTER]);
  keep.push([tEnd - 1, tEnd + 7]);
  if (tCase != null) keep.push([tCase + 1.5, tCase + 11]);
  if (tFloor != null) keep.push([tFloor + 1, L]);
  keep.sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const [a, b] of keep) {
    const lo = Math.max(0, a), hi = Math.min(L, b);
    if (hi <= lo) continue;
    if (merged.length && lo <= merged[merged.length - 1][1] + 0.6) merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], hi);
    else merged.push([lo, hi]);
  }
  // segments: real time inside the windows, sped up in the gaps
  const segs = [];
  for (let i = 0; i < merged.length; i++) {
    if (i > 0) {
      const gap = merged[i][0] - merged[i - 1][1];
      if (gap > 0.05) {
        const speed = Math.min(MAX_SPEED, Math.max(2, gap / GAP_OUT));
        // a gap of the case page loading or navigation is cut, not sped up
        if (!(tCase != null && merged[i][0] >= tCase && merged[i - 1][1] <= tCase + 1.5) && !(tFloor != null && merged[i][0] >= tFloor && merged[i - 1][1] <= tFloor + 1)) {
          segs.push({ src0: merged[i - 1][1], src1: merged[i][0], speed });
        }
      }
    }
    segs.push({ src0: merged[i][0], src1: merged[i][1], speed: 1 });
  }

  // chapter cards go in at these source times (the first moment of each kind)
  const firstCap = (re, agent) => captions.find((c) => (!agent || c.agent === agent) && re.test(c.text))?.s;
  const cardAt = {
    pick: markAt(/^fix section/) ?? tFix - 1,
    plan: firstCap(/Warden (reads|writes)/, "warden"),
    scout: firstCap(/^Scout/, "scout"),
    vera: firstCap(/^Vera/, "vera"),
    iris: firstCap(/Iris asks/, "iris") ?? firstCap(/Iris/, "warden"),
    evidence: tCase != null ? tCase + 1.5 : null, // where the kept part of the case page begins
  };

  // the output timeline
  const items = [];
  let t = 0;
  const INTRO = 5.5;
  items.push({ type: "card", key: "intro", from: 0, to: INTRO });
  t = INTRO;
  const used = new Set();
  const cardFor = (s0, s1) =>
    CHAPTERS.filter((c) => !used.has(c.key) && cardAt[c.key] != null && cardAt[c.key] >= s0 - 0.01 && cardAt[c.key] < s1).sort((a, b) => cardAt[a.key] - cardAt[b.key]);
  const voiceLen = (v) => (v && voices[v] ? voices[v][1] - voices[v][0] : 0);
  const outLines = [];
  for (const sg of segs) {
    let s = sg.src0;
    for (const ch of cardFor(sg.src0, sg.src1)) {
      const at = Math.max(s, cardAt[ch.key]);
      if (at > s) {
        items.push({ type: "clip", from: t, to: t + (at - s) / sg.speed, src0: s, speed: sg.speed });
        t += (at - s) / sg.speed;
        s = at;
      }
      const dur = Math.max(3.2, voiceLen(ch.voice) + 1.1);
      items.push({ type: "card", key: ch.key, from: t, to: t + dur, chapter: ch, number: [...used].length + 1 });
      if (ch.voice && voices[ch.voice]) outLines.push([ch.agent, voices[ch.voice][0], voices[ch.voice][1], t + 0.6, lines[ch.voice]]);
      t += dur;
      used.add(ch.key);
    }
    items.push({ type: "clip", from: t, to: t + (sg.src1 - s) / sg.speed, src0: s, speed: sg.speed });
    t += (sg.src1 - s) / sg.speed;
  }
  const OUTRO = 8;
  items.push({ type: "card", key: "end", from: t, to: t + OUTRO });
  t += OUTRO;

  // captions in output time: each shows from its moment until the next (at least 2.4 s)
  const outOf = (s) => {
    for (const it of items) if (it.type === "clip" && s >= it.src0 && s <= it.src0 + (it.to - it.from) * it.speed) return it.from + (s - it.src0) / it.speed;
    return null;
  };
  const caps = captions
    .map((c) => ({ ...c, at: outOf(c.s) }))
    .filter((c) => c.at != null)
    .sort((a, b) => a.at - b.at);
  const outCaps = [];
  for (const c of caps) {
    const prev = outCaps[outCaps.length - 1];
    if (prev && c.at - prev.from < 1.2) {
      prev.text = c.text; // a burst of steps: show the latest
      prev.agent = c.agent;
      continue;
    }
    if (prev) prev.to = Math.max(prev.from + 2.4, Math.min(prev.to, c.at));
    outCaps.push({ from: c.at, to: c.at + 5, agent: c.agent, text: c.text });
  }

  return {
    total: t,
    items,
    captions: outCaps,
    lines: outLines,
    frames: frames.map((f) => [Math.round((f.ts - S0) * 1000) / 1000, f.file]),
    take,
  };
}
