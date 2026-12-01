// Shared by the ad (studio.html) and the long demo (demo.html): drawing helpers, the faces,
// subtitles, the synthesised music and the frame-by-frame renderer. Each page defines its own
// timeline: T, SCENES, TOTAL, LINES, draw(t) and prepare(t).
const CFG = window.__CONFIG;
const W = 1920, H = 1080;
const cv = document.getElementById("c");
const g = cv.getContext("2d");
const AGENTS = [
  { id: "warden", name: "Warden", role: "plans the work", color: "#b7a8f5" },
  { id: "scout", name: "Scout", role: "watches for alerts", color: "#7da3ff" },
  { id: "vera", name: "Vera", role: "checks if they matter", color: "#f0b86e" },
  { id: "mend", name: "Mend", role: "finds safe upgrades", color: "#5fc9d2" },
  { id: "iris", name: "Iris", role: "writes it up, asks first", color: "#d98ab8" },
];
const LIVE = "#6ccb94";
const FG = "#ededef", MUTED = "#a1a1aa", FAINT = "#6f6f78";
const DISPLAY = '"Hubot Sans", "Segoe UI", sans-serif';
const BODY = '"Mona Sans", "Segoe UI", sans-serif';
const MONO = '"Martian Mono", Consolas, monospace';

// ---------- easing and helpers ----------
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const ease = (x) => { x = clamp(x); return 1 - Math.pow(1 - x, 3); };
const easeInOut = (x) => { x = clamp(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
const back = (x) => { x = clamp(x); const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2); };
const win = (t, a, b, fade = 0.45) => clamp(Math.min((t - a) / fade, (b - t) / fade)); // 0..1 inside [a, b]

function text(str, x, y, { size = 48, weight = 700, font = DISPLAY, color = FG, align = "left", alpha = 1, spacing = 0 } = {}) {
  g.save();
  g.globalAlpha *= alpha;
  g.font = `${weight} ${size}px ${font}`;
  g.fillStyle = color;
  g.textAlign = align;
  g.textBaseline = "alphabetic";
  if (spacing) g.letterSpacing = `${spacing}px`;
  g.fillText(str, x, y);
  g.restore();
}
function rrect(x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}

// ---------- the face (same marks as the site's Face component) ----------
const MOUTH = { happy: "M16 29q8 8 16 0", normal: "M18 31h12", sad: "M17 34q7-6 14 0", annoyed: "M17 32.5l14-1.5" };
// Vera and Iris: the same hair, glasses, lashes and blush as the site's faces (dark-theme hair)
const HAIR = { vera: "#7a5640", iris: "#9a5a43" };
const WHO = { "#f0b86e": "vera", "#d98ab8": "iris" };
function face(cx, cy, r, color, { mood = "normal", talking = 0, blink = 0, alpha = 1 } = {}) {
  const who = WHO[String(color).toLowerCase()];
  g.save();
  g.globalAlpha *= alpha;
  g.translate(cx - r, cy - r);
  g.scale(r / 24, r / 24);
  if (who === "iris") {
    g.fillStyle = HAIR.iris;
    g.fill(new Path2D("M5 46 C1.6 34 1.4 16 8 9 C13 3.4 35 3.4 40 9 C46.6 16 46.4 34 43 46 C40.5 47.4 37 47.4 35.5 46 L35.5 30 L12.5 30 L12.5 46 C11 47.4 7.5 47.4 5 46 Z"));
  }
  if (who === "vera") {
    g.fillStyle = HAIR.vera;
    g.beginPath(); g.arc(24, 4.2, 4.2, 0, Math.PI * 2); g.fill();
    g.strokeStyle = color; g.lineWidth = 1.6; g.lineCap = "round"; g.stroke(new Path2D("M20.6 7.4 Q24 8.8 27.4 7.4"));
  }
  if (who) {
    // the women's faces sit a little smaller, framed by the hair
    const k = who === "vera" ? 0.86 : 0.82;
    g.translate(24, who === "vera" ? 26.5 : 24.5); g.scale(k, k); g.translate(-24, -24);
  }
  g.beginPath(); g.arc(24, 24, 22, 0, Math.PI * 2);
  g.fillStyle = "#1c1c1f"; g.fill();
  g.lineWidth = talking > 0 ? 3 : 2.2; g.strokeStyle = color; g.stroke();
  if (who === "vera") { g.fillStyle = HAIR.vera; g.fill(new Path2D("M3.4 24 C3.4 11 12 3.2 24 3.2 C36 3.2 44.6 11 44.6 24 C42.5 16.5 37 11.8 30 10.6 C25 13.6 16 14.6 7.2 17.4 C5.4 19.4 4.2 21.6 3.4 24 Z")); }
  if (who === "iris") {
    g.fillStyle = HAIR.iris; g.fill(new Path2D("M3.4 25 C3.4 11 12 3.2 24 3.2 C36 3.2 44.6 11 44.6 25 C43 18.5 39 13.6 33.5 11.6 C27.5 15.4 19 13.6 14.5 10.6 C9.4 13.2 5.6 18.4 3.4 25 Z"));
    g.save(); g.translate(36.7, 9.5); g.rotate((32 * Math.PI) / 180); g.fillStyle = color; rrect(-3.2, -1.3, 6.4, 2.6, 1.3); g.fill(); g.restore();
  }
  const ey = who ? 23 : 21;
  g.fillStyle = FG;
  const eyeH = 1 - blink * 0.9;
  for (const ex of [18, 30]) { g.beginPath(); g.ellipse(ex, ey, 2.4, 2.4 * eyeH, 0, 0, Math.PI * 2); g.fill(); }
  if (who === "iris") { g.strokeStyle = FG; g.lineWidth = 1.2; g.lineCap = "round"; g.lineJoin = "round"; g.stroke(new Path2D("M20.6 21.9 Q18 19.6 15.4 21.9 l-1.1 -0.8 M27.4 21.9 Q30 19.6 32.6 21.9 l1.1 -0.8")); }
  if (who) {
    g.save(); g.globalAlpha *= 0.22; g.fillStyle = color;
    for (const bx of [12.6, 35.4]) { g.beginPath(); g.arc(bx, 29, 2.9, 0, Math.PI * 2); g.fill(); }
    g.restore();
  }
  if (who === "vera") { g.strokeStyle = FG; g.lineWidth = 1.3; g.stroke(new Path2D("M22.6 23 a4.6 4.6 0 1 1 -9.2 0 a4.6 4.6 0 1 1 9.2 0 Z M34.6 23 a4.6 4.6 0 1 1 -9.2 0 a4.6 4.6 0 1 1 9.2 0 Z M22.6 22.4 Q24 21.3 25.4 22.4")); }
  if (talking > 0) {
    g.fillStyle = FG; g.beginPath(); g.ellipse(24, who ? 32 : 31, 5, 1 + 3 * talking, 0, 0, Math.PI * 2); g.fill();
  } else {
    g.strokeStyle = FG; g.lineWidth = 2; g.lineCap = "round";
    if (who) g.translate(0, 1.5);
    g.stroke(new Path2D(MOUTH[mood] || MOUTH.normal));
  }
  g.restore();
}
const blinkAt = (t, seed) => { const p = 4.2 + (seed % 7) * 0.37; const k = ((t + seed * 0.83) % p) / p; return k > 0.965 ? Math.sin((k - 0.965) / 0.035 * Math.PI) : 0; };

// ---------- the shield logo ----------
function shield(cx, cy, s, progress, alpha = 1) {
  g.save();
  g.globalAlpha *= alpha;
  g.translate(cx, cy); g.scale(s / 24, s / 24); g.translate(-12, -12);
  const p = new Path2D("M12 2.5 4.5 5.4v6.1c0 4.8 3.2 8.6 7.5 10 4.3-1.4 7.5-5.2 7.5-10V5.4L12 2.5z");
  const check = new Path2D("m8.6 12.2 2.4 2.4 4.6-4.8");
  g.lineWidth = 1.6; g.lineJoin = "round"; g.lineCap = "round"; g.strokeStyle = FG;
  g.setLineDash([60, 60]); g.lineDashOffset = 60 * (1 - progress);
  g.stroke(p);
  g.setLineDash([14, 14]); g.lineDashOffset = 14 * (1 - clamp((progress - 0.6) / 0.4));
  g.strokeStyle = LIVE; g.stroke(check);
  g.restore();
}

// ---------- background: a quiet grid of dots that drifts ----------
function background(t, glow = 0.5) {
  g.fillStyle = "#0b0b0c"; g.fillRect(0, 0, W, H);
  const grad = g.createRadialGradient(W * 0.5, H * 0.45, 50, W * 0.5, H * 0.45, W * 0.7);
  grad.addColorStop(0, `rgba(255,255,255,${0.05 * glow})`); grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad; g.fillRect(0, 0, W, H);
  g.fillStyle = "rgba(255,255,255,0.05)";
  const off = (t * 8) % 48;
  for (let y = -48 + off; y < H; y += 48) for (let x = 0; x < W; x += 48) g.fillRect(x, y, 2, 2);
}

// ---------- footage in a browser window ----------
const current = {}; // clip -> the decoded frame for the time being drawn
function browser(name, t, start, dur, { url = "guard-desk.vercel.app", zoomFrom = 1, zoomTo = 1.05, y0 = 175 } = {}) {
  const v = current[name];
  const k = clamp((t - start) / dur);
  const appear = ease((t - start) / 0.7);
  const leave = ease((start + dur - t) / 0.5);
  const a = Math.min(appear, leave);
  const fw = 1480, bar = 44, fh = Math.round(fw * 9 / 16) + bar;
  const x = (W - fw) / 2, y = y0 + (1 - appear) * 60;
  g.save();
  g.globalAlpha = a;
  g.shadowColor = "rgba(0,0,0,0.6)"; g.shadowBlur = 60; g.shadowOffsetY = 24;
  rrect(x, y, fw, fh, 18); g.fillStyle = "#131315"; g.fill();
  g.shadowColor = "transparent";
  rrect(x, y, fw, fh, 18); g.clip();
  g.fillStyle = "#1c1c1f"; g.fillRect(x, y, fw, bar);
  for (const [i, c] of ["#3a3a40", "#3a3a40", "#3a3a40"].entries()) { g.beginPath(); g.arc(x + 26 + i * 22, y + bar / 2, 6, 0, Math.PI * 2); g.fillStyle = c; g.fill(); }
  rrect(x + fw / 2 - 230, y + 9, 460, bar - 18, 13); g.fillStyle = "#26262a"; g.fill();
  text(url, x + fw / 2, y + bar / 2 + 6, { size: 16, weight: 500, font: BODY, color: MUTED, align: "center" });
  if (v && v.naturalWidth) {
    const z = zoomFrom + (zoomTo - zoomFrom) * easeInOut(k);
    const cw = fw, ch = fh - bar;
    const sw = v.naturalWidth / z, sh = v.naturalHeight / z;
    const sx = (v.naturalWidth - sw) / 2, sy = (v.naturalHeight - sh) / 2;
    g.drawImage(v, sx, sy, sw, sh, x, y + bar, cw, ch);
    // a blend toward the next recorded frame (see the demo's frame blending)
    const nx = current[name + "_next"];
    if (nx && nx.naturalWidth) {
      g.globalAlpha = a * current[name + "_w"];
      g.drawImage(nx, sx, sy, sw, sh, x, y + bar, cw, ch);
      g.globalAlpha = a;
    }
  }
  g.restore();
}

// headline over footage: an eyebrow and a line, top left, sliding in
function headline(eyebrow, line, t, start, dur) {
  const a = Math.min(ease((t - start - 0.15) / 0.6), ease((start + dur - t) / 0.4));
  const dx = (1 - ease((t - start - 0.15) / 0.7)) * -40;
  text(eyebrow.toUpperCase(), 220 + dx, 92, { size: 20, weight: 600, font: MONO, color: LIVE, alpha: a, spacing: 3 });
  text(line, 218 + dx, 150, { size: 52, weight: 800, alpha: a });
}

// subtitles for the voices: the speaker's name in their colour, wrapped to two lines if needed
function subtitle(str, who, t, start, end) {
  const a = Math.min(ease((t - start) / 0.25), ease((end - t) / 0.25));
  if (a <= 0) return;
  g.save();
  g.globalAlpha = a;
  const label = `${who}: `;
  g.font = `700 34px ${BODY}`;
  const wl = g.measureText(label).width;
  g.font = `500 34px ${BODY}`;
  const max = 1480;
  const words = str.split(" ");
  const lines = [""];
  for (const w of words) {
    const tryLine = lines[lines.length - 1] ? lines[lines.length - 1] + " " + w : w;
    const room = lines.length === 1 ? max - wl : max;
    if (g.measureText(tryLine).width > room && lines[lines.length - 1]) lines.push(w);
    else lines[lines.length - 1] = tryLine;
  }
  const widths = lines.map((l, i) => g.measureText(l).width + (i === 0 ? wl : 0));
  const w = Math.max(...widths) + 64;
  const lh = 46;
  const h = 26 + lines.length * lh;
  const top = H - 70 - h;
  rrect((W - w) / 2, top, w, h, Math.min(36, h / 2));
  g.fillStyle = "rgba(10,10,12,0.88)";
  g.fill();
  const ag = AGENTS.find((x) => x.name === who);
  g.textBaseline = "middle";
  g.textAlign = "left";
  lines.forEach((l, i) => {
    const y = top + 13 + lh / 2 + i * lh;
    let x = (W - widths[i]) / 2;
    if (i === 0) {
      g.font = `700 34px ${BODY}`;
      g.fillStyle = ag ? ag.color : FG;
      g.fillText(label, x, y);
      x += wl;
    }
    g.font = `500 34px ${BODY}`;
    g.fillStyle = FG;
    g.fillText(l, x, y);
  });
  g.restore();
}

// ---------- music: an original track, synthesised ----------
// 96 bpm, A minor: Am - F - C - G, two bars each. Pads from the start, then bass and kick,
// then hats and an arpeggio for the footage, resolving on the end card.
function music(ctx, out, t0) {
  const beat = 60 / 96, bar = beat * 4;
  const N2F = (n) => 440 * Math.pow(2, (n - 69) / 12);
  const CH = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]; // A minor, F, C, G (midi)
  const BASS = [45, 41, 36, 43];
  const bars = Math.ceil(TOTAL / bar) + 1;
  const busComp = ctx.createDynamicsCompressor();
  busComp.threshold.value = -16; busComp.ratio.value = 3;
  busComp.connect(out);

  // a room reverb from a generated impulse (decaying stereo noise)
  const verb = ctx.createConvolver();
  const ir = ctx.createBuffer(2, ctx.sampleRate * 2.6, ctx.sampleRate);
  for (let c = 0; c < 2; c++) {
    const d = ir.getChannelData(c);
    for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / d.length, 3.2);
  }
  verb.buffer = ir;
  const verbGain = ctx.createGain(); verbGain.gain.value = 0.32;
  verb.connect(verbGain); verbGain.connect(busComp);

  const padBus = ctx.createBiquadFilter(); padBus.type = "lowpass"; padBus.frequency.value = 950; padBus.Q.value = 0.5;
  const padGain = ctx.createGain(); padGain.gain.value = 0.13;
  padBus.connect(padGain); padGain.connect(busComp); padGain.connect(verb);
  // the pads breathe with the kick (a gentle pump), once the beat is in
  for (let bt = t0 + T.problem[0]; bt < t0 + T.end[0]; bt += beat) {
    padGain.gain.setValueAtTime(0.06, bt);
    padGain.gain.linearRampToValueAtTime(0.13, bt + beat * 0.6);
  }
  // a simple stereo-ish delay for space
  const delay = ctx.createDelay(1); delay.delayTime.value = beat * 0.75;
  const fb = ctx.createGain(); fb.gain.value = 0.28; const wet = ctx.createGain(); wet.gain.value = 0.22;
  delay.connect(fb); fb.connect(delay); delay.connect(wet); wet.connect(busComp);

  const tStart = (name) => T[name][0];
  for (let b = 0; b < bars; b += 2) {
    const at = t0 + b * bar;
    if (b * bar > TOTAL + 1) break;
    const ci = (b / 2) % 4;
    // pad: two detuned saws per note, slow swell
    for (const n of CH[ci]) for (const det of [-7, 7]) {
      const o = ctx.createOscillator(); o.type = "sawtooth"; o.frequency.value = N2F(n); o.detune.value = det;
      const e = ctx.createGain(); e.gain.setValueAtTime(0, at); e.gain.linearRampToValueAtTime(0.5, at + 1.2); e.gain.setValueAtTime(0.5, at + 2 * bar - 0.6); e.gain.linearRampToValueAtTime(0, at + 2 * bar + 0.4);
      o.connect(e); e.connect(padBus); o.start(at); o.stop(at + 2 * bar + 0.5);
    }
    // bass from the problem scene on
    if (b * bar >= tStart("problem") - 0.1) for (let i = 0; i < 8; i++) {
      const bt = at + i * beat;
      const o = ctx.createOscillator(); o.type = "triangle"; o.frequency.value = N2F(BASS[ci]);
      const e = ctx.createGain(); e.gain.setValueAtTime(0.0001, bt); e.gain.exponentialRampToValueAtTime(0.32, bt + 0.02); e.gain.exponentialRampToValueAtTime(0.0001, bt + beat * 0.9);
      o.connect(e); e.connect(busComp); o.start(bt); o.stop(bt + beat);
    }
    // arpeggio over the footage
    if (b * bar >= tStart("live") - bar && b * bar < tStart("end")) for (let i = 0; i < 16; i++) {
      const bt = at + i * beat / 2;
      const n = CH[ci][i % 3] + 12 + (i % 6 === 5 ? 12 : 0);
      const o = ctx.createOscillator(); o.type = "triangle"; o.frequency.value = N2F(n);
      const e = ctx.createGain(); e.gain.setValueAtTime(0.0001, bt); e.gain.exponentialRampToValueAtTime(0.07, bt + 0.01); e.gain.exponentialRampToValueAtTime(0.0001, bt + 0.28);
      o.connect(e); e.connect(busComp); e.connect(delay); e.connect(verb); o.start(bt); o.stop(bt + 0.3);
    }
  }
  // drums
  const noise = ctx.createBuffer(1, ctx.sampleRate * 0.2, ctx.sampleRate);
  const nd = noise.getChannelData(0); for (let i = 0; i < nd.length; i++) nd[i] = Math.random() * 2 - 1;
  for (let bt = t0 + tStart("problem"); bt < t0 + tStart("end") + 2 * bar; bt += beat) {
    const beatNo = Math.round((bt - t0) / beat);
    if (beatNo % 2 === 0) { // kick on 1 and 3
      const o = ctx.createOscillator(); o.type = "sine";
      o.frequency.setValueAtTime(140, bt); o.frequency.exponentialRampToValueAtTime(42, bt + 0.16);
      const e = ctx.createGain(); e.gain.setValueAtTime(0.9, bt); e.gain.exponentialRampToValueAtTime(0.001, bt + 0.32);
      o.connect(e); e.connect(busComp); o.start(bt); o.stop(bt + 0.34);
    }
    if (bt - t0 >= tStart("live") - 0.1) { // hats on the off-beat during the footage
      const h = ctx.createBufferSource(); h.buffer = noise;
      const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 7000;
      const e = ctx.createGain(); const ht = bt + beat / 2;
      e.gain.setValueAtTime(0.12, ht); e.gain.exponentialRampToValueAtTime(0.001, ht + 0.06);
      h.connect(hp); hp.connect(e); e.connect(busComp); h.start(ht); h.stop(ht + 0.07);
    }
  }
  // a soft whoosh on each scene change
  const long = ctx.createBuffer(1, ctx.sampleRate * 1.2, ctx.sampleRate);
  const ld = long.getChannelData(0); for (let i = 0; i < ld.length; i++) ld[i] = Math.random() * 2 - 1;
  for (const [n] of SCENES.slice(1)) {
    const at = t0 + T[n][0] - 0.45;
    const src = ctx.createBufferSource(); src.buffer = long;
    const bp = ctx.createBiquadFilter(); bp.type = "bandpass"; bp.Q.value = 1.2;
    bp.frequency.setValueAtTime(400, at); bp.frequency.exponentialRampToValueAtTime(3200, at + 0.45); bp.frequency.exponentialRampToValueAtTime(900, at + 0.9);
    const e = ctx.createGain(); e.gain.setValueAtTime(0.0001, at); e.gain.exponentialRampToValueAtTime(0.09, at + 0.4); e.gain.exponentialRampToValueAtTime(0.0001, at + 0.95);
    src.connect(bp); bp.connect(e); e.connect(busComp); e.connect(verb); src.start(at); src.stop(at + 1);
  }
  // a short riser into the end card
  {
    const at = t0 + T.end[0] - 2.2;
    const o = ctx.createOscillator(); o.type = "sawtooth";
    o.frequency.setValueAtTime(110, at); o.frequency.exponentialRampToValueAtTime(880, at + 2.1);
    const lp = ctx.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.setValueAtTime(300, at); lp.frequency.exponentialRampToValueAtTime(4000, at + 2.1);
    const e = ctx.createGain(); e.gain.setValueAtTime(0.0001, at); e.gain.exponentialRampToValueAtTime(0.05, at + 2.0); e.gain.exponentialRampToValueAtTime(0.0001, at + 2.25);
    o.connect(lp); lp.connect(e); e.connect(busComp); e.connect(verb); o.start(at); o.stop(at + 2.3);
  }
  // a last chord that rings out on the end card
  const endAt = t0 + tStart("end") + 0.2;
  for (const n of [57, 60, 64, 69]) {
    const o = ctx.createOscillator(); o.type = "triangle"; o.frequency.value = N2F(n);
    const e = ctx.createGain(); e.gain.setValueAtTime(0.0001, endAt); e.gain.exponentialRampToValueAtTime(0.09, endAt + 0.05); e.gain.exponentialRampToValueAtTime(0.0001, endAt + 6);
    o.connect(e); e.connect(busComp); e.connect(delay); e.connect(verb); o.start(endAt); o.stop(endAt + 6.2);
  }
}

// ---------- render: every frame at an exact time, then the soundtrack offline ----------
const FPS = 60;
async function fonts() {
  for (const f of [`800 80px "Hubot Sans"`, `700 52px "Hubot Sans"`, `500 30px "Mona Sans"`, `700 34px "Mona Sans"`, `600 28px "Mona Sans"`, `400 30px "Mona Sans"`, `600 20px "Martian Mono"`, `400 26px "Martian Mono"`]) await document.fonts.load(f);
}

function soundtrack(ctx, out, buffers) {
  const t0 = 0;
  const master = ctx.createGain(); master.gain.value = 0.9; master.connect(out);
  const musicBus = ctx.createGain(); musicBus.connect(master);
  const voiceBus = ctx.createGain(); voiceBus.gain.value = 1.15; voiceBus.connect(master);
  music(ctx, musicBus, t0);
  musicBus.gain.setValueAtTime(1, t0);
  for (const [who, a, b, at] of LINES) {
    const src = ctx.createBufferSource(); src.buffer = buffers[who];
    src.connect(voiceBus); src.start(t0 + at, a, b - a);
    musicBus.gain.setTargetAtTime(0.32, t0 + at - 0.25, 0.08);
    musicBus.gain.setTargetAtTime(1, t0 + at + (b - a) + 0.1, 0.25);
  }
  master.gain.setValueAtTime(0.9, t0 + TOTAL - 1.4);
  master.gain.linearRampToValueAtTime(0, t0 + TOTAL);
}

function b64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
function wav(buf) {
  const ch = buf.numberOfChannels, len = buf.length, rate = buf.sampleRate;
  const out = new DataView(new ArrayBuffer(44 + len * ch * 2));
  const str = (o, x) => { for (let i = 0; i < x.length; i++) out.setUint8(o + i, x.charCodeAt(i)); };
  str(0, "RIFF"); out.setUint32(4, 36 + len * ch * 2, true); str(8, "WAVEfmt ");
  out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, ch, true);
  out.setUint32(24, rate, true); out.setUint32(28, rate * ch * 2, true); out.setUint16(32, ch * 2, true); out.setUint16(34, 16, true);
  str(36, "data"); out.setUint32(40, len * ch * 2, true);
  const data = [...Array(ch).keys()].map((c) => buf.getChannelData(c));
  let o = 44;
  for (let i = 0; i < len; i++) for (let c = 0; c < ch; c++) { const v = Math.max(-1, Math.min(1, data[c][i])); out.setInt16(o, v < 0 ? v * 0x8000 : v * 0x7fff, true); o += 2; }
  return new Uint8Array(out.buffer);
}

async function render() {
  await fonts();
  // the soundtrack first (offline, sample-accurate)
  const octx = new OfflineAudioContext(2, Math.ceil((TOTAL + 0.3) * 48000), 48000);
  const buffers = {};
  for (const who of ["warden", "scout", "vera", "mend", "iris"]) {
    buffers[who] = await octx.decodeAudioData(await (await fetch(`/web/public/voices/${who}.wav`)).arrayBuffer());
  }
  soundtrack(octx, octx.destination, buffers);
  const audio = wav(await octx.startRendering());
  for (let i = 0; i < audio.length; i += 4 << 20) await window.sink("audio", b64(audio.subarray(i, i + (4 << 20))), 0);

  // then the picture, frame by frame
  const options = [
    { kind: "ivf", conf: { codec: "vp09.00.41.08", width: W, height: H, bitrate: 18_000_000, framerate: FPS, latencyMode: "quality" } },
    { kind: "h264", conf: { codec: "avc1.640033", width: W, height: H, bitrate: 18_000_000, framerate: FPS, latencyMode: "quality", avc: { format: "annexb" } } },
  ];
  let chosen = null;
  for (const o of options) if ((await VideoEncoder.isConfigSupported(o.conf)).supported) { chosen = o; break; }
  await window.sink("begin", chosen.kind, Math.ceil(TOTAL * FPS));
  const sends = [];
  let failure = null;
  const enc = new VideoEncoder({
    output: (chunk) => {
      const b = new Uint8Array(chunk.byteLength);
      chunk.copyTo(b);
      sends.push(window.sink("frame", b64(b), chunk.timestamp));
    },
    error: (e) => (failure = e),
  });
  enc.configure(chosen.conf);
  const frames = Math.ceil(TOTAL * FPS);
  for (let i = 0; i < frames; i++) {
    const t = i / FPS;
    await prepare(t);
    draw(t);
    const vf = new VideoFrame(cv, { timestamp: Math.round((i * 1e6) / FPS), duration: Math.round(1e6 / FPS) });
    enc.encode(vf, { keyFrame: i % 120 === 0 });
    vf.close();
    if (failure) throw failure;
    while (enc.encodeQueueSize > 6) await new Promise((r) => setTimeout(r, 2));
    if (i % 300 === 0) await window.sink("progress", String(i), frames);
  }
  await enc.flush();
  await Promise.all(sends);
  await window.sink("end", "", 0);
}

window.__render = render;
window.__fonts = fonts;
window.__prepare = (t) => prepare(t); // defined by the page, looked up when called
window.__frame = (t) => draw(t); // for still previews
window.__total = () => TOTAL;
