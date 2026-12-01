"use client";

/**
 * The team's office in 3D (three.js). Five agents sit at their desks, each turned to its own
 * laptop: the visitor sees them three-quarter on, heads bent to their screens, not staring out.
 * Working agents lean in, type and read (their eyes run along the lines), and the screen's light
 * falls on their faces. Idle ones sit back, glance around and have a coffee that steams. An agent
 * waiting for Uzair taps the desk under an amber lamp with a ring over its head. Warden's
 * hand-offs fly across the room as a sheet of paper, and the agent who gets it hops.
 *
 * Names and speech bubbles are HTML laid over the canvas, so they stay sharp and readable, and
 * the name badges are the buttons (the keyboard path); clicking an agent in the scene works too.
 * Colours come from the site's own tokens and follow the light/dark theme; the window shows the
 * visitor's real day or night. Falls back to the SVG room when WebGL is missing, and stands still
 * for visitors who ask for reduced motion.
 *
 * Frame-exact capture for the videos: set window.__guardTime (ms) and, if wanted,
 * window.__guardRoomTilt, then call window.__guardRoomRender().
 */
import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { agentName } from "@/lib/format";
import type { AgentId } from "@/lib/types";
import { Room, type Flight, type RoomAgent, type Screen } from "./Room";

declare global {
  interface Window {
    __guardTime?: number;
    __guardRoomRender?: () => void;
    /** For video capture: the camera's tilt set directly (radians), instead of following the pointer. */
    __guardRoomTilt?: { x: number; y: number };
  }
}

const IDS: AgentId[] = ["warden", "scout", "trace", "mend", "herald"];
const W = 9.4; // room width (x)
const D = 7.4; // room depth (z)
const H = 3.1; // wall height

// Each agent faces +x or +z, the open sides of the room, so the camera sees faces turned to laptops.
const FACE_X = 0;
const FACE_Z = -Math.PI / 2;
type Spot = { id: AgentId; x: number; z: number; yaw: number };
const SPOTS: Spot[] = [
  { id: "warden", x: 4.6, z: 1.15, yaw: FACE_Z },
  { id: "scout", x: 1.1, z: 3.0, yaw: FACE_X },
  { id: "trace", x: 7.35, z: 2.55, yaw: FACE_Z },
  { id: "mend", x: 1.1, z: 5.75, yaw: FACE_X },
  { id: "herald", x: 4.75, z: 4.75, yaw: FACE_X },
];

const SEAT = 0.5;
const DESK_X = 0.84; // desk centre, in front of the agent (local x)
const DESK_DEPTH = 0.86;
const DESK_WIDTH = 1.55;
const TOP = 0.76; // desk top height
const Y = new THREE.Vector3(0, 1, 0);

// Vera (id "trace") and Iris (id "herald") are women: hair, eyelashes, Iris's pendant
const FEMALE = new Set<AgentId>(["trace", "herald"]);

const STATE_WORD = { working: "working", waiting: "waiting for Uzair", idle: "between jobs" } as const;

// ---------- small deterministic helpers (the same time gives the same frame) ----------
const hash = (s: string) => {
  let h = 2166136261;
  for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return h >>> 0;
};
const rnd = (seed: number, k: number) => {
  let x = Math.imul(seed ^ Math.imul(k + 1, 0x9e3779b1), 0x85ebca6b);
  x ^= x >>> 13;
  x = Math.imul(x, 0xc2b2ae35);
  x ^= x >>> 16;
  return (x >>> 0) / 4294967296;
};
/** Eye openness: each agent blinks on its own schedule, sometimes twice. */
function eyeOpen(t: number, seed: number): number {
  const period = 3.1 + rnd(seed, 7) * 2.6;
  const k = Math.floor(t / period);
  const at = k * period + 0.3 + rnd(seed, k) * (period - 0.9);
  const d = t - at;
  if (d >= 0 && d < 0.13) return 0.12;
  if (rnd(seed, k + 991) > 0.72 && d >= 0.24 && d < 0.36) return 0.12;
  return 1;
}
/** Smooth wandering in [-1, 1], different per agent. */
const wander = (t: number, seed: number) => 0.6 * Math.sin(t * 0.37 + (seed % 7)) + 0.4 * Math.sin(t * 0.71 + (seed % 5) * 1.3);

function canvasTexture(w: number, h: number, draw: (g: CanvasRenderingContext2D) => void): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  draw(c.getContext("2d")!);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

type Props = { agents: Record<AgentId, RoomAgent>; flights: Flight[]; screen?: Screen; selected: AgentId | null };

type Station = {
  spot: Spot;
  seed: number;
  root: THREE.Group;
  upper: THREE.Group;
  torso: THREE.Mesh;
  head: THREE.Group;
  eyes: THREE.Mesh[];
  eyeBase: THREE.Vector3[];
  mouths: Record<string, THREE.Object3D>;
  brows: THREE.Mesh[];
  arms: { limb: THREE.Mesh; fore: THREE.Mesh; elbow: THREE.Mesh; hand: THREE.Mesh; side: number }[];
  bulb: THREE.MeshBasicMaterial;
  glow: THREE.Sprite;
  screenMat: THREE.MeshBasicMaterial;
  screenTex: THREE.CanvasTexture;
  logo: THREE.MeshBasicMaterial;
  light: THREE.PointLight;
  steam: THREE.Sprite[];
  halo: THREE.Mesh;
  ring: THREE.Mesh;
  disc: THREE.Mesh;
  hit: THREE.Mesh;
  antenna?: THREE.MeshBasicMaterial;
  card: THREE.MeshStandardMaterial | null;
  landAt: number;
};

class Office {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 200);
  private center = new THREE.Vector3(4.5, 0.9, 3.7);
  private width = 1;
  private height = 1;
  private tilt = { x: 0, y: 0, tx: 0, ty: 0 };
  private stations: Station[] = [];
  private tones = new Map<string, { mat: THREE.MeshStandardMaterial; p: number }>();
  private agentMats = new Map<string, { mat: THREE.MeshStandardMaterial; id: AgentId; mix: number; toward: "white" | "black" }>();
  private agentBasics: { mat: THREE.MeshBasicMaterial | THREE.SpriteMaterial; id: AgentId; mix: number }[] = [];
  private palette = { bg: new THREE.Color("#f6f6f7"), fg: new THREE.Color("#111113"), live: new THREE.Color("#157f3c"), warn: new THREE.Color("#a16207"), dark: false };
  private agentColor: Record<string, THREE.Color> = {};
  private faceMat = new THREE.MeshStandardMaterial({ color: "#f1ede6", roughness: 0.65 });
  private inkMat = new THREE.MeshStandardMaterial({ color: "#1b1b1f", roughness: 0.4 });
  private glowTex: THREE.CanvasTexture;
  private sky: { tex: THREE.CanvasTexture; drawn: number; night: boolean | null };
  private wallScreen: { tex: THREE.CanvasTexture; key: string };
  private hemi: THREE.HemisphereLight;
  private sun: THREE.DirectionalLight;
  private fill: THREE.DirectionalLight;
  private floorLamp: THREE.PointLight;
  private floorLampBulb: THREE.MeshBasicMaterial;
  private sunPatch: THREE.Mesh;
  private plant: THREE.Group;
  private clockHands: { hour: THREE.Object3D; minute: THREE.Object3D };
  private flights = new Map<number, { to: AgentId; start: number; mesh: THREE.Mesh }>();
  private paperGeo = new THREE.PlaneGeometry(0.24, 0.17);
  private paperMat = new THREE.MeshStandardMaterial({ color: "#fbfbf8", side: THREE.DoubleSide, roughness: 0.9 });
  private props: Props;
  private hovered: AgentId | null = null;
  private raycaster = new THREE.Raycaster();
  private raf = 0;
  private visible = true;
  private tick = 0;
  private perf = { frames: 0, sum: 0, last: 0, level: 2 };
  readonly reduced: boolean;
  private els: { badge: Partial<Record<AgentId, HTMLElement | null>>; bubble: Partial<Record<AgentId, HTMLElement | null>> };
  onSelect?: (id: AgentId) => void;
  onHover?: (id: AgentId | null) => void;

  constructor(canvas: HTMLCanvasElement, props: Props, els: Office["els"], reduced: boolean) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.shadowMap.autoUpdate = false; // refreshed every other frame (see renderAt)
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    this.props = props;
    this.els = els;
    this.reduced = reduced;

    this.glowTex = canvasTexture(64, 64, (g) => {
      const r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
      r.addColorStop(0, "rgba(255,255,255,1)");
      r.addColorStop(0.35, "rgba(255,255,255,0.45)");
      r.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = r;
      g.fillRect(0, 0, 64, 64);
    });

    this.hemi = new THREE.HemisphereLight("#ffffff", "#8c8c90", 1.5);
    this.scene.add(this.hemi);
    // sunlight through the window on the left wall, casting the soft shadows
    this.sun = new THREE.DirectionalLight("#fff4e2", 1.7);
    this.sun.position.set(-3.2, 10, 5.2);
    this.sun.target.position.set(4.8, 0, 3.7);
    this.sun.castShadow = true;
    Object.assign(this.sun.shadow.camera, { left: -7, right: 7, top: 7, bottom: -7, near: 1, far: 30 });
    this.sun.shadow.mapSize.set(2048, 2048);
    this.sun.shadow.bias = -0.0006;
    this.sun.shadow.normalBias = 0.025;
    this.sun.shadow.radius = 4;
    this.scene.add(this.sun, this.sun.target);
    // a soft light from the visitor's side, so faces turned this way are lit
    this.fill = new THREE.DirectionalLight("#ffffff", 0.9);
    this.fill.position.set(14, 9, 13);
    this.scene.add(this.fill);

    this.sky = { tex: canvasTexture(320, 200, () => {}), drawn: -1, night: null };
    this.wallScreen = { tex: canvasTexture(512, 320, () => {}), key: "" };
    const lamp = this.buildRoom();
    this.floorLamp = lamp.light;
    this.floorLampBulb = lamp.bulb;
    this.sunPatch = lamp.patch;
    this.plant = lamp.plant;
    this.clockHands = lamp.hands;
    for (const s of SPOTS) this.stations.push(this.buildStation(s));
    this.applyTheme();
    this.setProps(props);
  }

  // ---------- materials that follow the theme ----------
  private tone(p: number, rough = 0.85, metal = 0): THREE.MeshStandardMaterial {
    const key = `${p}|${rough}|${metal}`;
    let t = this.tones.get(key);
    if (!t) {
      t = { mat: new THREE.MeshStandardMaterial({ roughness: rough, metalness: metal }), p };
      this.tones.set(key, t);
    }
    return t.mat;
  }
  private agentMat(id: AgentId, mix = 0, toward: "white" | "black" = "white", rough = 0.7): THREE.MeshStandardMaterial {
    const key = `${id}|${mix}|${toward}|${rough}`;
    let a = this.agentMats.get(key);
    if (!a) {
      a = { mat: new THREE.MeshStandardMaterial({ roughness: rough }), id, mix, toward };
      this.agentMats.set(key, a);
    }
    return a.mat;
  }
  private agentBasic(id: AgentId, mix = 0, sprite = false): THREE.MeshBasicMaterial | THREE.SpriteMaterial {
    const mat = sprite
      ? new THREE.SpriteMaterial({ map: this.glowTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })
      : new THREE.MeshBasicMaterial({ toneMapped: false });
    this.agentBasics.push({ mat, id, mix });
    return mat;
  }
  shade(p: number): THREE.Color {
    return this.palette.bg.clone().lerp(this.palette.fg, p / 100);
  }

  applyTheme() {
    const css = getComputedStyle(document.documentElement);
    const read = (name: string, fallback: string) => {
      const v = css.getPropertyValue(name).trim();
      try {
        return new THREE.Color(v || fallback);
      } catch {
        return new THREE.Color(fallback);
      }
    };
    this.palette.bg = read("--bg", "#f6f6f7");
    this.palette.fg = read("--fg", "#111113");
    this.palette.live = read("--live", "#157f3c");
    this.palette.warn = read("--status-warning", "#a16207");
    const hsl = { h: 0, s: 0, l: 0 };
    this.palette.bg.getHSL(hsl);
    this.palette.dark = hsl.l < 0.4;
    for (const id of IDS) this.agentColor[id] = read(`--agent-${id}`, "#888888");
    // the room is a little lighter than the page in the dark theme, so it reads as a lit room
    const lift = this.palette.dark ? 1 : 0;
    for (const { mat, p } of this.tones.values()) mat.color.copy(this.shade(Math.max(0, p + lift * (p < 40 ? 8 : 0))));
    for (const { mat, id, mix, toward } of this.agentMats.values())
      mat.color.copy(this.agentColor[id]).lerp(new THREE.Color(toward === "white" ? "#ffffff" : "#101012"), mix);
    for (const { mat, id, mix } of this.agentBasics) mat.color.copy(this.agentColor[id]).lerp(new THREE.Color("#ffffff"), mix);
    this.faceMat.color.set(this.palette.dark ? "#e6e1d8" : "#f3efe8");
    this.sky.night = null; // redraw
    this.wallScreen.key = "";
    this.applyLight();
    this.renderOnce();
  }

  private isNight(): boolean {
    const h = new Date().getHours() + new Date().getMinutes() / 60;
    return h < 6.5 || h > 18.5;
  }

  private applyLight() {
    const night = this.isNight();
    const dark = this.palette.dark;
    this.hemi.intensity = night ? 0.75 : dark ? 1.15 : 1.5;
    this.hemi.groundColor.copy(this.shade(45));
    this.sun.intensity = night ? 0.25 : dark ? 1.3 : 1.7;
    this.sun.color.set(night ? "#9fb2d9" : "#fff2dc");
    this.fill.intensity = night ? 0.5 : dark ? 0.75 : 0.9;
    this.floorLamp.intensity = night ? 3.2 : 1.1;
    this.floorLampBulb.color.set(night ? "#ffd9a0" : "#f3e2c4");
    (this.sunPatch.material as THREE.MeshBasicMaterial).opacity = night ? 0 : dark ? 0.1 : 0.22;
  }

  // ---------- the room ----------
  private add(geo: THREE.BufferGeometry, mat: THREE.Material, x: number, y: number, z: number, parent: THREE.Object3D = this.scene, shadow = true): THREE.Mesh {
    const m = new THREE.Mesh(geo, mat);
    m.position.set(x, y, z);
    m.castShadow = shadow;
    m.receiveShadow = true;
    parent.add(m);
    return m;
  }
  private rbox(w: number, h: number, d: number, r = 0.025) {
    return new RoundedBoxGeometry(w, h, d, 2, Math.min(r, w / 2 - 0.001, h / 2 - 0.001, d / 2 - 0.001));
  }

  private buildRoom() {
    // floor with planks (a texture in greys, multiplied by the floor tone)
    const planks = canvasTexture(512, 512, (g) => {
      g.fillStyle = "#ffffff";
      g.fillRect(0, 0, 512, 512);
      for (let row = 0; row < 8; row++) {
        const off = (row * 197) % 512;
        for (let i = -1; i < 3; i++) {
          const x = off + i * 256;
          g.fillStyle = `rgba(0,0,0,${0.02 + ((row * 7 + i * 3) % 4) * 0.012})`;
          g.fillRect(x, row * 64, 256, 64);
          g.fillStyle = "rgba(0,0,0,0.10)";
          g.fillRect(x, row * 64, 2, 64);
        }
        g.fillStyle = "rgba(0,0,0,0.12)";
        g.fillRect(0, row * 64, 512, 2);
      }
    });
    planks.wrapS = planks.wrapT = THREE.RepeatWrapping;
    planks.repeat.set(3, 2.3);
    const floorMat = this.tone(9, 0.9);
    floorMat.map = planks;
    const floor = this.add(new THREE.BoxGeometry(W, 0.1, D), floorMat, W / 2, -0.05, D / 2, this.scene, false);
    floor.receiveShadow = true;

    const wallMat = this.tone(6, 0.95);
    const back = this.add(new THREE.BoxGeometry(W + 0.16, H, 0.16), wallMat, W / 2 - 0.08, H / 2, -0.08, this.scene, false);
    const left = this.add(new THREE.BoxGeometry(0.16, H, D), wallMat, -0.08, H / 2, D / 2, this.scene, false);
    back.receiveShadow = left.receiveShadow = true;
    // wall tops and skirting
    this.add(new THREE.BoxGeometry(W + 0.17, 0.03, 0.17), this.tone(30), W / 2 - 0.08, H + 0.015, -0.08, this.scene, false);
    this.add(new THREE.BoxGeometry(0.17, 0.03, D), this.tone(30), -0.08, H + 0.015, D / 2, this.scene, false);
    this.add(new THREE.BoxGeometry(W, 0.12, 0.03), this.tone(16), W / 2, 0.06, 0.015, this.scene, false);
    this.add(new THREE.BoxGeometry(0.03, 0.12, D), this.tone(16), 0.015, 0.06, D / 2, this.scene, false);

    // the window on the left wall, with the visitor's real sky
    const win = new THREE.Group();
    win.position.set(0.01, 1.85, 3.55);
    this.scene.add(win);
    const skyMesh = new THREE.Mesh(new THREE.PlaneGeometry(2.3, 1.4), new THREE.MeshBasicMaterial({ map: this.sky.tex, toneMapped: false }));
    skyMesh.rotation.y = Math.PI / 2;
    win.add(skyMesh);
    const frame = this.tone(28, 0.6);
    for (const [w, h, d, y, z] of [
      [0.08, 0.08, 2.46, 0.74, 0],
      [0.08, 0.08, 2.46, -0.74, 0],
      [0.08, 1.56, 0.08, 0, 1.19],
      [0.08, 1.56, 0.08, 0, -1.19],
      [0.05, 0.05, 2.3, 0, 0],
      [0.05, 1.4, 0.05, 0, 0],
    ] as const)
      this.add(new THREE.BoxGeometry(w, h, d), frame, 0.03, y, z, win, false);
    this.add(this.rbox(0.2, 0.05, 2.6, 0.015), this.tone(22), 0.09, -0.79, 0, win, true);
    // the patch of sunlight on the floor
    const patchTex = canvasTexture(128, 128, (g) => {
      const r = g.createLinearGradient(0, 0, 128, 0);
      r.addColorStop(0, "rgba(255,240,210,0.9)");
      r.addColorStop(1, "rgba(255,240,210,0)");
      g.fillStyle = r;
      g.fillRect(0, 8, 128, 112);
    });
    const patch = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 2.4), new THREE.MeshBasicMaterial({ map: patchTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false }));
    patch.rotation.x = -Math.PI / 2;
    patch.position.set(1.35, 0.012, 3.85);
    this.scene.add(patch);

    // the screen on the back wall, with the desk's real numbers
    this.add(this.rbox(2.35, 1.45, 0.06, 0.03), this.tone(70, 0.5), 1.95, 1.95, 0.04, this.scene, false);
    const wall = new THREE.Mesh(new THREE.PlaneGeometry(2.22, 1.32), new THREE.MeshBasicMaterial({ map: this.wallScreen.tex, toneMapped: false }));
    wall.position.set(1.95, 1.95, 0.075);
    this.scene.add(wall);

    // the plan board behind Warden: the card of whoever is working lights up
    this.add(this.rbox(2.5, 1.2, 0.05, 0.02), this.tone(16, 0.95), 4.6, 2.05, 0.03, this.scene, false);
    const order: AgentId[] = ["scout", "trace", "mend", "herald"];
    const cards: Record<string, THREE.MeshStandardMaterial> = {};
    order.forEach((id, i) => {
      const x = 3.7 + i * 0.6;
      const card = new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.9, emissive: "#000000" });
      cards[id] = card;
      this.add(new THREE.BoxGeometry(0.44, 0.8, 0.015), card, x, 2.07, 0.065, this.scene, false);
      this.add(new THREE.BoxGeometry(0.44, 0.08, 0.017), this.agentMat(id), x, 1.71, 0.067, this.scene, false);
      for (let l = 0; l < 3; l++) this.add(new THREE.BoxGeometry(0.3 - l * 0.06, 0.03, 0.017), this.tone(40), x - 0.03 - l * 0.03, 2.33 - l * 0.13, 0.067, this.scene, false);
    });
    this.cardMats = cards;

    // a clock with the visitor's time
    const clock = new THREE.Group();
    clock.position.set(6.55, 2.35, 0.05);
    this.scene.add(clock);
    const face = this.add(new THREE.CylinderGeometry(0.33, 0.33, 0.05, 40), this.tone(2, 0.5), 0, 0, 0, clock, false);
    face.rotation.x = Math.PI / 2;
    const rim = this.add(new THREE.TorusGeometry(0.33, 0.025, 8, 40), this.tone(70, 0.4), 0, 0, 0.02, clock, false);
    rim.rotation.z = 0;
    const hand = (len: number, w: number) => {
      const pivot = new THREE.Group();
      pivot.position.z = 0.04;
      clock.add(pivot);
      this.add(new THREE.BoxGeometry(w, len, 0.01), this.inkMat, 0, len / 2 - 0.03, 0, pivot, false);
      return pivot;
    };
    const hands = { hour: hand(0.18, 0.035), minute: hand(0.27, 0.022) };

    // a bookshelf
    const shelf = new THREE.Group();
    shelf.position.set(8.35, 0, 0.26);
    this.scene.add(shelf);
    const wood = this.tone(24, 0.85);
    this.add(new THREE.BoxGeometry(1.7, 0.05, 0.46), wood, 0, 2.3, 0, shelf);
    this.add(new THREE.BoxGeometry(0.05, 2.3, 0.46), wood, -0.85, 1.15, 0, shelf);
    this.add(new THREE.BoxGeometry(0.05, 2.3, 0.46), wood, 0.85, 1.15, 0, shelf);
    const bookTones = [36, 52, 28, 64, 44, 58];
    [0.04, 0.8, 1.56].forEach((y, row) => {
      this.add(new THREE.BoxGeometry(1.66, 0.04, 0.44), wood, 0, y, 0, shelf);
      let x = -0.78;
      let k = 0;
      while (x < 0.7) {
        const w = 0.07 + rnd(row * 31 + 5, k) * 0.07;
        const h = 0.42 + rnd(row * 17 + 3, k) * 0.24;
        const colored = rnd(row * 11 + 9, k) > 0.82;
        const mat = colored ? this.agentMat(IDS[(row + k) % 5], 0.15, "black") : this.tone(bookTones[(row * 3 + k) % bookTones.length], 0.8);
        const b = this.add(new THREE.BoxGeometry(w, h, 0.3), mat, x + w / 2, y + 0.02 + h / 2, 0.02, shelf);
        if (rnd(row * 13 + 1, k) > 0.9) b.rotation.z = 0.12;
        x += w + 0.008;
        k++;
      }
    });

    // a plant in the corner
    const plant = new THREE.Group();
    plant.position.set(0.5, 0, 0.5);
    this.scene.add(plant);
    const pot = this.add(new THREE.CylinderGeometry(0.26, 0.2, 0.48, 24), this.tone(30, 0.7), 0, 0.24, 0, plant);
    pot.castShadow = true;
    const leaves = new THREE.Group();
    leaves.position.y = 0.48;
    plant.add(leaves);
    const leafA = new THREE.MeshStandardMaterial({ color: "#4f7a5c", roughness: 0.7 });
    const leafB = new THREE.MeshStandardMaterial({ color: "#628f6d", roughness: 0.7 });
    for (let i = 0; i < 9; i++) {
      const a = (i / 9) * Math.PI * 2;
      const leaf = this.add(new THREE.SphereGeometry(0.11, 12, 8), i % 2 ? leafA : leafB, Math.cos(a) * 0.12, 0.38 + (i % 3) * 0.1, Math.sin(a) * 0.12, leaves);
      leaf.scale.set(0.55, 3.0, 1.1);
      leaf.rotation.set(Math.sin(a) * 0.55, -a, Math.cos(a) * -0.55);
    }

    // a rug under the middle of the room
    this.add(this.rbox(3.8, 0.02, 2.8, 0.01), this.tone(14, 1), 3.7, 0.012, 4.4, this.scene, false);
    this.add(this.rbox(3.5, 0.022, 2.5, 0.01), this.tone(10, 1), 3.7, 0.014, 4.4, this.scene, false);

    // a floor lamp, warm at night
    const fl = new THREE.Group();
    fl.position.set(9.0, 0, 1.25);
    this.scene.add(fl);
    this.add(new THREE.CylinderGeometry(0.22, 0.24, 0.04, 24), this.tone(60, 0.5, 0.3), 0, 0.02, 0, fl);
    this.add(new THREE.CylinderGeometry(0.02, 0.02, 1.9, 8), this.tone(60, 0.5, 0.3), 0, 0.97, 0, fl);
    this.add(new THREE.CylinderGeometry(0.17, 0.3, 0.34, 28, 1, true), new THREE.MeshStandardMaterial({ color: "#efe6d6", side: THREE.DoubleSide, roughness: 0.9, emissive: "#ffcf8a", emissiveIntensity: 0.35 }), 0, 1.92, 0, fl, false);
    const lampBulb = new THREE.MeshBasicMaterial({ color: "#ffd9a0", toneMapped: false });
    this.add(new THREE.SphereGeometry(0.06, 12, 8), lampBulb, 0, 1.84, 0, fl, false);
    const lampLight = new THREE.PointLight("#ffcf8a", 1.2, 6, 1.6);
    lampLight.position.set(0, 1.75, 0);
    fl.add(lampLight);

    // a low cabinet with the office coffee machine
    const cab = new THREE.Group();
    cab.position.set(0.3, 0, 1.75);
    this.scene.add(cab);
    this.add(this.rbox(0.5, 0.72, 1.0, 0.03), this.tone(20, 0.8), 0, 0.36, 0, cab);
    this.add(new THREE.BoxGeometry(0.01, 0.6, 0.002), this.tone(35), 0.25, 0.36, 0, cab, false);
    this.add(this.rbox(0.32, 0.38, 0.3, 0.04), this.tone(72, 0.4, 0.3), 0, 0.91, -0.2, cab);
    this.add(new THREE.BoxGeometry(0.02, 0.06, 0.14), this.tone(85, 0.3), 0.165, 0.98, -0.2, cab, false);
    this.add(new THREE.CylinderGeometry(0.04, 0.035, 0.08, 14), this.tone(1, 0.5), 0.06, 0.76, -0.2, cab);
    this.add(new THREE.CylinderGeometry(0.04, 0.035, 0.08, 14), this.tone(1, 0.5), 0.05, 0.76, 0.18, cab);
    this.add(new THREE.CylinderGeometry(0.04, 0.035, 0.08, 14), this.agentMat("herald", 0.2), -0.05, 0.76, 0.3, cab);

    // Mend's toolbox
    const tb = new THREE.Group();
    tb.position.set(0.75, 0, 6.95);
    this.scene.add(tb);
    this.add(this.rbox(0.7, 0.36, 0.4, 0.04), this.agentMat("mend", 0.1, "black"), 0, 0.18, 0, tb);
    const handle = this.add(new THREE.TorusGeometry(0.12, 0.02, 6, 16, Math.PI), this.tone(60, 0.5, 0.3), 0, 0.36, 0, tb);
    handle.rotation.y = 0;

    return { light: lampLight, bulb: lampBulb, patch, plant: leaves, hands };
  }
  private cardMats: Record<string, THREE.MeshStandardMaterial> = {};

  // ---------- one agent's station ----------
  private buildStation(spot: Spot): Station {
    const id = spot.id;
    const seed = hash(id);
    const root = new THREE.Group();
    root.position.set(spot.x, 0, spot.z);
    root.rotation.y = spot.yaw;
    this.scene.add(root);

    // chair
    const chairMat = this.tone(62, 0.6);
    this.add(new THREE.CylinderGeometry(0.3, 0.3, 0.03, 20), this.tone(70, 0.5, 0.3), 0, 0.03, 0, root);
    this.add(new THREE.CylinderGeometry(0.03, 0.03, 0.42, 8), this.tone(70, 0.5, 0.3), 0, 0.25, 0, root);
    this.add(this.rbox(0.56, 0.08, 0.56, 0.035), chairMat, 0, SEAT - 0.04, 0, root);
    this.add(this.rbox(0.08, 0.6, 0.52, 0.035), chairMat, -0.3, SEAT + 0.38, 0, root);

    // desk
    const deskTop = this.tone(3, 0.55);
    this.add(this.rbox(DESK_DEPTH, 0.05, DESK_WIDTH, 0.02), deskTop, DESK_X, TOP - 0.025, 0, root);
    for (const [dx, dz] of [
      [-1, -1],
      [-1, 1],
      [1, -1],
      [1, 1],
    ])
      this.add(new THREE.BoxGeometry(0.05, TOP - 0.05, 0.05), this.tone(55, 0.5, 0.2), DESK_X + dx * (DESK_DEPTH / 2 - 0.06), (TOP - 0.05) / 2, dz * (DESK_WIDTH / 2 - 0.06), root);

    // laptop: the screen faces the agent; the visitor sees the lid's back with the agent's mark
    const lapMat = this.tone(58, 0.35, 0.4);
    this.add(this.rbox(0.36, 0.022, 0.5, 0.01), lapMat, 0.67, TOP + 0.011, 0, root);
    this.add(new THREE.BoxGeometry(0.2, 0.004, 0.42), this.tone(80, 0.6), 0.64, TOP + 0.023, 0, root, false);
    const lid = new THREE.Group();
    lid.position.set(0.845, TOP + 0.02, 0);
    lid.rotation.z = -0.22;
    root.add(lid);
    this.add(this.rbox(0.018, 0.33, 0.5, 0.008), lapMat, 0, 0.165, 0, lid);
    const screenTex = canvasTexture(128, 160, (g) => {
      g.fillStyle = "#0f1115";
      g.fillRect(0, 0, 128, 160);
      for (let i = 0; i < 16; i++) {
        const indent = (i * 37) % 3;
        const w = 20 + ((i * 53) % 70);
        g.fillStyle = i % 4 === 0 ? "#e8e8ea" : i % 3 === 0 ? "#ffffff" : "#8b9099";
        g.globalAlpha = i % 4 === 0 ? 0.9 : 0.6;
        g.fillRect(10 + indent * 10, 6 + i * 10, w, 4);
      }
    });
    screenTex.wrapT = THREE.RepeatWrapping;
    screenTex.repeat.set(1, 0.5);
    const screenMat = new THREE.MeshBasicMaterial({ map: screenTex, toneMapped: false });
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.46, 0.29), screenMat);
    screen.position.set(-0.0095, 0.17, 0);
    screen.rotation.y = -Math.PI / 2;
    lid.add(screen);
    const logo = this.agentBasic(id, 0) as THREE.MeshBasicMaterial;
    const mark = new THREE.Mesh(new THREE.CircleGeometry(0.035, 20), logo);
    mark.position.set(0.0095, 0.18, 0);
    mark.rotation.y = Math.PI / 2;
    lid.add(mark);
    // the screen's light on the agent's face
    const light = new THREE.PointLight("#ffffff", 0, 1.5, 2);
    light.position.set(0.55, TOP + 0.3, 0);
    root.add(light);

    // desk lamp: green while working, amber while waiting, off between jobs
    const lampPos = new THREE.Vector3(1.1, TOP, 0.6);
    const metal = this.tone(66, 0.4, 0.4);
    this.add(new THREE.CylinderGeometry(0.07, 0.08, 0.025, 16), metal, lampPos.x, TOP + 0.012, lampPos.z, root);
    this.add(new THREE.CylinderGeometry(0.012, 0.012, 0.4, 6), metal, lampPos.x, TOP + 0.2, lampPos.z, root);
    const shade = this.add(new THREE.ConeGeometry(0.09, 0.12, 16, 1, true), new THREE.MeshStandardMaterial({ color: "#5a5a60", side: THREE.DoubleSide, roughness: 0.5 }), lampPos.x - 0.06, TOP + 0.38, lampPos.z, root);
    shade.rotation.z = 0.5;
    const bulb = new THREE.MeshBasicMaterial({ color: "#555555", toneMapped: false });
    this.add(new THREE.SphereGeometry(0.035, 12, 8), bulb, lampPos.x - 0.09, TOP + 0.34, lampPos.z, root, false);
    const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0 }));
    glow.position.set(lampPos.x - 0.09, TOP + 0.33, lampPos.z);
    glow.scale.set(0.5, 0.5, 0.5);
    root.add(glow);

    // a mug, steaming while the agent is between jobs
    const mugPos = new THREE.Vector3(0.55, TOP, -0.56);
    this.add(new THREE.CylinderGeometry(0.048, 0.044, 0.1, 16), this.tone(1, 0.5), mugPos.x, TOP + 0.05, mugPos.z, root);
    this.add(new THREE.CylinderGeometry(0.04, 0.04, 0.005, 16), new THREE.MeshStandardMaterial({ color: "#4a3426", roughness: 0.3 }), mugPos.x, TOP + 0.095, mugPos.z, root, false);
    const mh = this.add(new THREE.TorusGeometry(0.03, 0.01, 6, 12), this.tone(1, 0.5), mugPos.x, TOP + 0.05, mugPos.z - 0.05, root);
    mh.rotation.y = 0;
    const steam: THREE.Sprite[] = [];
    for (let i = 0; i < 3; i++) {
      const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, color: this.palette.dark ? "#9a9aa0" : "#c8c8cc", transparent: true, depthWrite: false, opacity: 0 }));
      s.position.set(mugPos.x, TOP + 0.15, mugPos.z);
      s.scale.setScalar(0.1);
      root.add(s);
      steam.push(s);
    }

    this.buildProp(id, root);

    // ---- the agent ----
    const legMat = this.agentMat(id, 0.45, "black", 0.8);
    const bodyMat = this.agentMat(id, 0, "white", 0.65);
    for (const side of [1, -1]) {
      this.limb(new THREE.Vector3(0.02, SEAT + 0.08, side * 0.11), new THREE.Vector3(0.44, SEAT + 0.08, side * 0.12), 0.085, legMat, root);
      this.limb(new THREE.Vector3(0.44, SEAT + 0.08, side * 0.12), new THREE.Vector3(0.47, 0.07, side * 0.12), 0.075, legMat, root);
      this.add(this.rbox(0.2, 0.07, 0.11, 0.03), this.tone(75, 0.6), 0.53, 0.035, side * 0.12, root);
    }
    const upper = new THREE.Group();
    upper.position.set(0, SEAT + 0.04, 0);
    root.add(upper);
    const torso = this.add(new THREE.CapsuleGeometry(0.205, 0.32, 6, 16), bodyMat, 0, 0.34, 0, upper);
    torso.scale.set(0.95, 1, 1.12);
    const head = new THREE.Group();
    head.position.set(0.03, 0.9, 0);
    head.rotation.order = "YZX";
    upper.add(head);
    this.add(new THREE.SphereGeometry(0.25, 28, 20), this.faceMat, 0, 0, 0, head);
    // ears in the agent's colour, so heads read as characters, not balls (Iris's hair covers hers)
    if (id !== "herald") for (const side of [1, -1]) this.add(new THREE.SphereGeometry(0.06, 12, 8), bodyMat, -0.02, 0, side * 0.245, head);

    const onHead = (elev: number, az: number, r = 0.245) => new THREE.Vector3(Math.cos(elev) * Math.cos(az) * r, Math.sin(elev) * r, Math.cos(elev) * Math.sin(az) * r);
    const eyes: THREE.Mesh[] = [];
    const eyeBase: THREE.Vector3[] = [];
    for (const side of [1, -1]) {
      const p = onHead(0.12, side * 0.4);
      const e = this.add(new THREE.SphereGeometry(0.036, 12, 10), this.inkMat, p.x, p.y, p.z, head, false);
      e.scale.set(0.55, 1.3, 0.95);
      eyes.push(e);
      eyeBase.push(p.clone());
    }
    if (FEMALE.has(id)) {
      // eyelashes at the outer corner of each eye
      for (const side of [1, -1]) {
        const p = onHead(0.21, side * 0.53, 0.247);
        const lash = this.add(new THREE.BoxGeometry(0.008, 0.012, 0.05), this.inkMat, p.x, p.y, p.z, head, false);
        lash.rotation.x = side * 0.75;
      }
    }
    const mouthAt = onHead(-0.3, 0, 0.243);
    const smile = new THREE.TorusGeometry(0.055, 0.013, 6, 14, Math.PI);
    smile.rotateZ(Math.PI);
    smile.rotateY(Math.PI / 2);
    const frown = new THREE.TorusGeometry(0.05, 0.013, 6, 14, Math.PI);
    frown.rotateY(Math.PI / 2);
    const mouths: Record<string, THREE.Object3D> = {
      happy: this.add(smile, this.inkMat, mouthAt.x, mouthAt.y + 0.03, 0, head, false),
      normal: this.add(new THREE.BoxGeometry(0.014, 0.018, 0.1), this.inkMat, mouthAt.x, mouthAt.y, 0, head, false),
      sad: this.add(frown, this.inkMat, mouthAt.x - 0.01, mouthAt.y - 0.03, 0, head, false),
      annoyed: this.add(new THREE.BoxGeometry(0.014, 0.018, 0.1), this.inkMat, mouthAt.x, mouthAt.y, 0, head, false),
    };
    mouths.annoyed.rotation.x = 0.18;
    const brows: THREE.Mesh[] = [];
    for (const side of [1, -1]) {
      const p = onHead(0.42, side * 0.4, 0.25);
      const b = this.add(new THREE.BoxGeometry(0.014, 0.018, 0.09), this.inkMat, p.x, p.y, p.z, head, false);
      b.userData.side = side;
      brows.push(b);
    }
    const antenna = this.buildHeadwear(id, head, upper, bodyMat);

    // arms reach for the keyboard; their angles are set every frame
    const arms: Station["arms"] = [];
    for (const side of [1, -1]) {
      const limb = this.add(new THREE.CylinderGeometry(0.062, 0.058, 1, 10), bodyMat, 0, 0, 0, root);
      const fore = this.add(new THREE.CylinderGeometry(0.056, 0.05, 1, 10), bodyMat, 0, 0, 0, root);
      const elbow = this.add(new THREE.SphereGeometry(0.058, 10, 8), bodyMat, 0, 0, 0, root);
      const hand = this.add(new THREE.SphereGeometry(0.056, 12, 10), this.faceMat, 0, 0, 0, root);
      arms.push({ limb, fore, elbow, hand, side });
    }

    // a ring over the head while waiting for Uzair
    const halo = this.add(new THREE.TorusGeometry(0.2, 0.016, 8, 36), this.agentBasic(id, 0.1) as THREE.MeshBasicMaterial, 0.03, SEAT + 1.32, 0, root, false);
    halo.rotation.x = Math.PI / 2;
    // the selection ring on the floor
    const ringMat = this.agentBasic(id, 0) as THREE.MeshBasicMaterial;
    ringMat.transparent = true;
    ringMat.opacity = 0;
    ringMat.depthWrite = false;
    const ring = this.add(new THREE.RingGeometry(0.66, 0.72, 48), ringMat, 0.45, 0.02, 0, root, false);
    ring.rotation.x = -Math.PI / 2;
    const discMat = this.agentBasic(id, 0) as THREE.MeshBasicMaterial;
    discMat.transparent = true;
    discMat.opacity = 0;
    discMat.depthWrite = false;
    const disc = this.add(new THREE.CircleGeometry(0.66, 48), discMat, 0.45, 0.018, 0, root, false);
    disc.rotation.x = -Math.PI / 2;
    // what the pointer hits
    const hit = new THREE.Mesh(new THREE.BoxGeometry(1.9, 1.9, 1.6), new THREE.MeshBasicMaterial({ visible: false }));
    hit.position.set(0.55, 0.95, 0);
    hit.userData.agent = id;
    root.add(hit);

    return {
      spot,
      seed,
      root,
      upper,
      torso,
      head,
      eyes,
      eyeBase,
      mouths,
      brows,
      arms,
      bulb,
      glow,
      screenMat,
      screenTex,
      logo,
      light,
      steam,
      halo,
      ring,
      disc,
      hit,
      antenna,
      card: null,
      landAt: -10,
    };
  }

  private limb(a: THREE.Vector3, b: THREE.Vector3, r: number, mat: THREE.Material, parent: THREE.Object3D) {
    const m = this.add(new THREE.CylinderGeometry(r, r, 1, 10), mat, 0, 0, 0, parent);
    this.orient(m, a, b);
    this.add(new THREE.SphereGeometry(r, 10, 8), mat, b.x, b.y, b.z, parent);
    return m;
  }
  private orient(m: THREE.Object3D, a: THREE.Vector3, b: THREE.Vector3) {
    const dir = b.clone().sub(a);
    const len = dir.length();
    m.position.copy(a).addScaledVector(dir, 0.5);
    m.quaternion.setFromUnitVectors(Y, dir.normalize());
    m.scale.set(1, len, 1);
  }

  /** Where the elbow goes for a shoulder and a hand: two bones, the elbow bending down and out. */
  private elbow(shoulder: THREE.Vector3, hand: THREE.Vector3, side: number): THREE.Vector3 {
    const L1 = 0.3;
    const L2 = 0.31;
    const dir = hand.clone().sub(shoulder);
    const d = Math.min(dir.length(), L1 + L2 - 0.001);
    dir.normalize();
    const a = (L1 * L1 - L2 * L2 + d * d) / (2 * d);
    const h = Math.sqrt(Math.max(0, L1 * L1 - a * a));
    const pole = new THREE.Vector3(-0.2, -1, side * 0.55);
    pole.addScaledVector(dir, -pole.dot(dir)).normalize();
    return shoulder.clone().addScaledVector(dir, a).addScaledVector(pole, h);
  }

  private buildHeadwear(id: AgentId, head: THREE.Group, upper: THREE.Group, bodyMat: THREE.Material): THREE.MeshBasicMaterial | undefined {
    const accent = this.agentMat(id, 0.3, "black", 0.5);
    if (id === "warden") {
      // a headset: Warden is the one who talks to everyone
      const band = new THREE.TorusGeometry(0.265, 0.02, 8, 28, Math.PI);
      band.rotateY(Math.PI / 2);
      this.add(band, accent, -0.02, 0, 0, head, false);
      for (const side of [1, -1]) {
        const cup = this.add(new THREE.CylinderGeometry(0.075, 0.075, 0.05, 16), accent, -0.02, 0, side * 0.26, head, false);
        cup.rotation.x = Math.PI / 2;
      }
      this.limb(new THREE.Vector3(-0.01, -0.03, 0.27), new THREE.Vector3(0.2, -0.13, 0.12), 0.012, accent, head);
      return undefined;
    }
    if (id === "scout") {
      // an antenna with a light: Scout watches the advisory feeds
      this.add(new THREE.CylinderGeometry(0.012, 0.012, 0.2, 6), accent, 0, 0.33, 0, head, false);
      const tip = new THREE.MeshBasicMaterial({ color: "#ffffff", toneMapped: false });
      this.agentBasics.push({ mat: tip, id, mix: 0.2 });
      this.add(new THREE.SphereGeometry(0.035, 12, 8), tip, 0, 0.45, 0, head, false);
      return tip;
    }
    if (id === "trace") {
      // Vera: dark hair in a bun, and round glasses (she reads the code)
      const hair = new THREE.MeshStandardMaterial({ color: "#3a2a20", roughness: 0.75 });
      const cap = this.add(new THREE.SphereGeometry(0.262, 32, 16, 0, Math.PI * 2, 0, Math.PI * 0.42), hair, 0, 0, 0, head, false);
      cap.rotation.z = 0.3;
      const back = this.add(new THREE.SphereGeometry(0.266, 24, 16, -Math.PI * 0.5, Math.PI, Math.PI * 0.3, Math.PI * 0.32), hair, 0, 0, 0, head, false);
      (back.material as THREE.MeshStandardMaterial).side = THREE.DoubleSide;
      this.add(new THREE.SphereGeometry(0.105, 18, 14), hair, -0.2, 0.17, 0, head);
      const band = this.add(new THREE.TorusGeometry(0.07, 0.016, 8, 20), this.agentMat("trace", 0.1, "black"), -0.15, 0.14, 0, head, false);
      band.rotation.set(0, 0, 0.9);
      band.rotateY(Math.PI / 2);
      for (const side of [1, -1]) {
        const ring = new THREE.TorusGeometry(0.058, 0.009, 6, 20);
        ring.rotateY(Math.PI / 2);
        this.add(ring, this.inkMat, 0.245, 0.03, side * 0.095, head, false);
      }
      this.add(new THREE.BoxGeometry(0.01, 0.01, 0.07), this.inkMat, 0.255, 0.04, 0, head, false);
      return undefined;
    }
    if (id === "mend") {
      // a hard hat: Mend does the upgrades
      this.add(new THREE.SphereGeometry(0.27, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2), bodyMat, 0, 0.05, 0, head);
      this.add(new THREE.CylinderGeometry(0.3, 0.3, 0.02, 28), bodyMat, 0.05, 0.06, 0, head);
      return undefined;
    }
    // Iris: a shoulder-length bob with a clip in her colour, and a pendant
    const hair = new THREE.MeshStandardMaterial({ color: "#5c3426", roughness: 0.7, side: THREE.DoubleSide });
    const cap = this.add(new THREE.SphereGeometry(0.264, 32, 16, 0, Math.PI * 2, 0, Math.PI * 0.42), hair, 0, 0, 0, head, false);
    cap.rotation.z = 0.28;
    // the bob: around the back and the sides, down to the jaw, leaving the face open
    this.add(new THREE.SphereGeometry(0.28, 32, 18, -Math.PI * 0.6, Math.PI * 1.2, Math.PI * 0.2, Math.PI * 0.56), hair, -0.01, -0.01, 0, head, false);
    const clip = this.add(new THREE.BoxGeometry(0.05, 0.018, 0.09), accent, 0.06, 0.2, 0.21, head, false);
    clip.rotation.set(-0.7, 0, 0.3);
    const chain = this.add(new THREE.TorusGeometry(0.135, 0.006, 6, 36), this.tone(80, 0.3, 0.6), 0.03, 0.66, 0, upper, false);
    chain.rotation.set(Math.PI / 2, 0.55, 0);
    this.add(new THREE.SphereGeometry(0.026, 12, 10), accent, 0.205, 0.6, 0, upper, false);
    return undefined;
  }

  private buildProp(id: AgentId, root: THREE.Group) {
    const at = new THREE.Vector3(0.78, TOP, 0.47);
    if (id === "warden") {
      // a clipboard with the plan
      const g = new THREE.Group();
      g.position.copy(at);
      g.rotation.y = 0.3;
      root.add(g);
      this.add(this.rbox(0.26, 0.012, 0.2, 0.005), this.tone(40, 0.8), 0, 0.006, 0, g);
      this.add(new THREE.BoxGeometry(0.22, 0.004, 0.17), this.tone(1, 0.9), 0, 0.014, 0, g, false);
      for (let i = 0; i < 3; i++) this.add(new THREE.BoxGeometry(0.15, 0.002, 0.012), this.agentMat("warden"), 0.01, 0.017, -0.05 + i * 0.045, g, false);
    } else if (id === "trace") {
      // a magnifying glass
      const g = new THREE.Group();
      g.position.copy(at).add(new THREE.Vector3(0, 0.012, 0));
      g.rotation.y = 0.6;
      root.add(g);
      const lens = this.add(new THREE.TorusGeometry(0.055, 0.01, 8, 24), this.tone(70, 0.4, 0.4), 0, 0, 0, g);
      lens.rotation.x = Math.PI / 2;
      const handle = this.add(new THREE.CylinderGeometry(0.012, 0.012, 0.11, 8), this.agentMat("trace", 0.2, "black"), 0.11, 0, 0, g);
      handle.rotation.z = Math.PI / 2;
    } else if (id === "herald") {
      // a tray of letters
      const g = new THREE.Group();
      g.position.copy(at);
      root.add(g);
      this.add(this.rbox(0.24, 0.05, 0.2, 0.01), this.tone(45, 0.7), 0, 0.025, 0, g);
      this.add(new THREE.BoxGeometry(0.2, 0.02, 0.16), this.tone(1, 0.9), 0, 0.055, 0, g, false);
      this.add(new THREE.BoxGeometry(0.06, 0.006, 0.06), this.agentMat("herald"), 0.02, 0.068, 0, g, false);
    } else if (id === "mend") {
      // a wrench
      const g = new THREE.Group();
      g.position.copy(at).add(new THREE.Vector3(0, 0.01, 0));
      g.rotation.y = -0.5;
      root.add(g);
      this.add(new THREE.BoxGeometry(0.2, 0.014, 0.035), this.tone(62, 0.4, 0.5), 0, 0, 0, g);
      const head = this.add(new THREE.TorusGeometry(0.035, 0.013, 6, 14, Math.PI * 1.5), this.agentMat("mend", 0.1, "black"), 0.12, 0, 0, g);
      head.rotation.x = Math.PI / 2;
    } else {
      // Scout: a pair of binoculars
      const g = new THREE.Group();
      g.position.copy(at).add(new THREE.Vector3(0, 0.035, 0));
      g.rotation.y = 0.4;
      root.add(g);
      for (const side of [1, -1]) {
        const c = this.add(new THREE.CylinderGeometry(0.03, 0.034, 0.12, 12), this.tone(70, 0.5), 0, 0, side * 0.037, g);
        c.rotation.z = Math.PI / 2;
      }
    }
  }

  // ---------- props in ----------
  setProps(p: Props) {
    this.props = p;
    const now = this.time();
    for (const f of p.flights) {
      if (!this.flights.has(f.id)) {
        const mesh = new THREE.Mesh(this.paperGeo, this.paperMat);
        mesh.castShadow = true;
        mesh.visible = false;
        this.scene.add(mesh);
        this.flights.set(f.id, { to: f.to, start: now, mesh });
      }
    }
    this.renderOnce();
  }

  time(): number {
    return (window.__guardTime ?? performance.now()) / 1000;
  }

  // ---------- the camera ----------
  resize(w: number, h: number) {
    this.width = Math.max(1, w);
    this.height = Math.max(1, h);
    this.renderer.setSize(this.width, this.height, false);
    this.fit();
    this.renderOnce();
  }
  private place(yaw: number, pitch: number) {
    const dir = new THREE.Vector3(1, 0.9, 1).normalize();
    dir.applyAxisAngle(Y, yaw);
    dir.y += pitch;
    dir.normalize();
    this.camera.position.copy(this.center).addScaledVector(dir, 40);
    this.camera.up.set(0, 1, 0);
    this.camera.lookAt(this.center);
    this.camera.updateMatrixWorld();
  }
  private fit() {
    this.place(0, 0);
    const inv = this.camera.matrixWorldInverse;
    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity,
      maxY = -Infinity;
    for (const x of [-0.2, W + 0.05])
      for (const y of [0, H + 0.05])
        for (const z of [-0.2, D + 0.05]) {
          const v = new THREE.Vector3(x, y, z).applyMatrix4(inv);
          minX = Math.min(minX, v.x);
          maxX = Math.max(maxX, v.x);
          minY = Math.min(minY, v.y);
          maxY = Math.max(maxY, v.y);
        }
    const aspect = this.width / this.height;
    let ew = (maxX - minX) * 1.04;
    let eh = (maxY - minY) * 1.06;
    if (ew / eh > aspect) eh = ew / aspect;
    else ew = eh * aspect;
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    Object.assign(this.camera, { left: cx - ew / 2, right: cx + ew / 2, top: cy + eh / 2, bottom: cy - eh / 2 });
    this.camera.updateProjectionMatrix();
  }
  pointer(nx: number | null, ny: number | null) {
    if (nx == null || ny == null) {
      this.tilt.tx = 0;
      this.tilt.ty = 0;
      this.setHover(null);
      return;
    }
    if (!this.reduced) {
      this.tilt.tx = (nx - 0.5) * 0.12;
      this.tilt.ty = (ny - 0.5) * 0.06;
    }
    this.setHover(this.pick(nx, ny));
  }
  pick(nx: number, ny: number): AgentId | null {
    this.raycaster.setFromCamera(new THREE.Vector2(nx * 2 - 1, -(ny * 2 - 1)), this.camera);
    const hits = this.raycaster.intersectObjects(
      this.stations.map((s) => s.hit),
      false,
    );
    return (hits[0]?.object.userData.agent as AgentId | undefined) ?? null;
  }
  private setHover(id: AgentId | null) {
    if (id === this.hovered) return;
    this.hovered = id;
    this.onHover?.(id);
    this.renderOnce();
  }

  // ---------- every frame ----------
  private drawSky(t: number) {
    const night = this.isNight();
    if (this.sky.night === night && t - this.sky.drawn < 0.1) return;
    this.sky.night = night;
    this.sky.drawn = t;
    const c = this.sky.tex.image as HTMLCanvasElement;
    const g = c.getContext("2d")!;
    const grad = g.createLinearGradient(0, 0, 0, c.height);
    grad.addColorStop(0, night ? "#0d1222" : "#9fbbd8");
    grad.addColorStop(1, night ? "#222a40" : "#dce7f1");
    g.fillStyle = grad;
    g.fillRect(0, 0, c.width, c.height);
    if (night) {
      g.fillStyle = "#ecebe2";
      g.beginPath();
      g.arc(232, 56, 16, 0, Math.PI * 2);
      g.fill();
      for (let i = 0; i < 18; i++) {
        const tw = this.reduced ? 0.8 : 0.5 + 0.5 * Math.sin(t * (1 + rnd(3, i)) + i);
        g.fillStyle = `rgba(245,242,230,${0.35 + tw * 0.6})`;
        g.fillRect(rnd(1, i) * c.width, rnd(2, i) * c.height * 0.85, 2, 2);
      }
    } else {
      g.fillStyle = "rgba(255,248,225,0.9)";
      g.beginPath();
      g.arc(78, 52, 18, 0, Math.PI * 2);
      g.fill();
      for (let i = 0; i < 3; i++) {
        const x = ((t * (6 + i * 2.5) + i * 140) % (c.width + 160)) - 80;
        const y = 40 + i * 48;
        g.fillStyle = "rgba(255,255,255,0.85)";
        for (const [dx, dy, r] of [
          [0, 0, 22],
          [24, -8, 18],
          [44, 2, 16],
          [-22, 4, 14],
        ])
          g.beginPath(), g.ellipse(x + dx, y + dy, r * 1.4, r * 0.7, 0, 0, Math.PI * 2), g.fill();
      }
    }
    this.sky.tex.needsUpdate = true;
  }

  private drawWallScreen() {
    const s = this.props.screen;
    const key = JSON.stringify(s ?? null);
    if (key === this.wallScreen.key) return;
    this.wallScreen.key = key;
    const c = this.wallScreen.tex.image as HTMLCanvasElement;
    const g = c.getContext("2d")!;
    g.fillStyle = "#0f1115";
    g.fillRect(0, 0, c.width, c.height);
    const font = getComputedStyle(document.body).fontFamily || "sans-serif";
    if (s) {
      g.fillStyle = `#${this.palette.live.getHexString()}`;
      g.beginPath();
      g.arc(34, 42, 8, 0, Math.PI * 2);
      g.fill();
      g.fillStyle = "#c9ccd3";
      g.font = `500 22px ${font}`;
      g.fillText(s.title, 52, 50);
      s.lines.slice(0, 4).forEach((l, i) => {
        g.fillStyle = i === 0 ? "#f2f3f5" : "#9aa0ab";
        g.font = i === 0 ? `700 44px ${font}` : `400 24px ${font}`;
        g.fillText(l, 26, 116 + i * 52 + (i > 0 ? 8 : 0), c.width - 50);
      });
    } else {
      g.fillStyle = "#3a3d44";
      g.fillRect(26, 40, 200, 14);
    }
    this.wallScreen.tex.needsUpdate = true;
  }

  private animate(t: number) {
    const reduced = this.reduced;
    const T = reduced ? 0 : t;
    // the camera eases toward the pointer tilt (or takes the tilt a capture script sets)
    const forced = window.__guardRoomTilt;
    if (forced) {
      this.tilt.x = forced.x;
      this.tilt.y = forced.y;
    } else {
      this.tilt.x += (this.tilt.tx - this.tilt.x) * 0.08;
      this.tilt.y += (this.tilt.ty - this.tilt.y) * 0.08;
    }
    this.place(this.tilt.x, this.tilt.y);

    const live = this.palette.live;
    const warn = this.palette.warn;
    for (const st of this.stations) {
      const id = st.spot.id;
      const a = this.props.agents[id] ?? { state: "idle", mood: "normal" };
      const working = a.state === "working";
      const waiting = a.state === "waiting";
      const s = st.seed;

      // posture: lean in to work, sit back between jobs
      const lean = working ? -0.17 : waiting ? -0.04 : 0.06;
      st.upper.rotation.z = lean + (reduced ? 0 : Math.sin(T * 1.6 + s) * 0.012);
      st.torso.scale.y = 1 + (reduced ? 0 : Math.sin(T * 1.6 + s) * 0.015);
      // the hop when a hand-off lands
      const since = T - st.landAt;
      st.root.position.y = !reduced && since > 0 && since < 0.5 ? Math.sin((since / 0.5) * Math.PI) * 0.09 : 0;

      // the head: bent to the screen while working; between jobs it looks around, but always away
      // from the visitor (toward the mug, the window or the room), never straight out of the scene
      const away = st.spot.yaw === FACE_X ? 1 : -1;
      const idleLook = away * (0.12 + 0.3 * (wander(T, s) + 1) * 0.5);
      const glance = working ? wander(T * 0.6, s) * 0.05 : waiting ? away * 0.06 * (1 + Math.sin(T * 0.8 + s)) : idleLook;
      st.head.rotation.y = glance;
      st.head.rotation.z = working ? -0.33 + Math.sin(T * 3 + s) * 0.015 : waiting ? -0.22 : -0.12 + wander(T * 0.7, s + 3) * 0.08;

      // eyes: blink on their own clock; while working they run along the lines of code
      const open = reduced ? 1 : eyeOpen(T, s);
      const scan = working && !reduced ? (((T * 0.9 + (s % 10) / 10) % 1) - 0.5) * 0.05 : 0;
      st.eyes.forEach((e, i) => {
        e.scale.y = 1.3 * open;
        e.position.set(st.eyeBase[i].x, st.eyeBase[i].y - (working ? 0.012 : 0), st.eyeBase[i].z + scan);
      });
      const mood = a.mood in st.mouths ? a.mood : "normal";
      for (const [k, m] of Object.entries(st.mouths)) m.visible = k === mood;
      st.brows.forEach((b) => {
        b.visible = mood === "sad" || mood === "annoyed";
        b.rotation.x = (mood === "sad" ? -0.45 : 0.45) * (b.userData.side as number);
      });

      // arms: typing, resting, or one hand tapping while waiting
      const l = st.upper.rotation.z;
      const cos = Math.cos(l);
      const sin = Math.sin(l);
      for (const arm of st.arms) {
        const sx = 0.03,
          sy = 0.56,
          sz = arm.side * 0.215;
        const shoulder = new THREE.Vector3(sx * cos - sy * sin, SEAT + 0.04 + sx * sin + sy * cos, sz);
        let hand: THREE.Vector3;
        if (working) {
          const tap = reduced ? 0 : Math.max(0, Math.sin(T * 17 + arm.side * 1.7 + s)) * 0.025;
          hand = new THREE.Vector3(0.57 + (reduced ? 0 : Math.sin(T * 5 + arm.side + s) * 0.015), TOP + 0.06 + tap, arm.side * 0.1);
        } else if (waiting && arm.side < 0) {
          const tap = reduced ? 0 : Math.max(0, Math.sin(T * 6 + s)) * 0.04;
          hand = new THREE.Vector3(0.5, TOP + 0.05 + tap, -0.24);
        } else {
          hand = new THREE.Vector3(0.44, TOP + 0.05, arm.side * 0.26);
        }
        const elbow = this.elbow(shoulder, hand, arm.side);
        this.orient(arm.limb, shoulder, elbow);
        this.orient(arm.fore, elbow, hand);
        arm.elbow.position.copy(elbow);
        arm.hand.position.copy(hand);
      }

      // screen, its light on the face, the logo and the lamp
      const agentC = this.agentColor[id];
      st.screenMat.color.setScalar(working ? 1 : waiting ? 0.75 : 0.3);
      if (working && !reduced) st.screenTex.offset.y = (T * 0.12 + (s % 100) / 100) % 1;
      st.light.color.copy(agentC).lerp(new THREE.Color("#ffffff"), 0.55);
      st.light.intensity = working ? 0.55 + (reduced ? 0 : Math.sin(T * 9 + s) * 0.05) : waiting ? 0.3 : 0.08;
      st.logo.color.copy(agentC).multiplyScalar(working ? 1 : 0.5);
      const pulse = reduced ? 1 : 0.65 + 0.35 * Math.sin(T * 3.2 + s);
      if (working) st.bulb.color.copy(live);
      else if (waiting) st.bulb.color.copy(warn).multiplyScalar(0.6 + 0.6 * pulse);
      else st.bulb.color.copy(this.shade(45));
      const gm = st.glow.material as THREE.SpriteMaterial;
      gm.color.copy(working ? live : warn);
      gm.opacity = working ? 0.55 : waiting ? 0.35 + 0.45 * pulse : 0;

      // the mug steams between jobs
      st.steam.forEach((p, i) => {
        const m = p.material as THREE.SpriteMaterial;
        if (working || reduced) {
          m.opacity = 0;
          return;
        }
        const ph = (T * 0.45 + i / 3 + (s % 7) / 7) % 1;
        p.position.y = TOP + 0.13 + ph * 0.3;
        p.position.x = 0.55 + Math.sin(ph * 6 + i) * 0.02;
        p.scale.setScalar(0.06 + ph * 0.12);
        m.opacity = Math.sin(ph * Math.PI) * 0.45;
      });

      // waiting ring, selection ring
      st.halo.visible = waiting;
      if (waiting) {
        st.halo.scale.setScalar(1 + (reduced ? 0 : Math.sin(T * 3 + s) * 0.08));
        st.halo.rotation.z = T * 0.6;
      }
      const sel = this.props.selected === id;
      const hov = this.hovered === id;
      (st.ring.material as THREE.MeshBasicMaterial).opacity = sel ? 0.95 : hov ? 0.6 : 0;
      (st.disc.material as THREE.MeshBasicMaterial).opacity = sel ? 0.16 : hov ? 0.08 : 0;
      if (st.antenna) st.antenna.color.copy(agentC).lerp(new THREE.Color("#ffffff"), 0.2).multiplyScalar(working || reduced ? 1 : 0.55 + 0.45 * pulse);

      const card = this.cardMats[id];
      if (card) card.emissive.copy(working ? agentC : new THREE.Color("#000000")).multiplyScalar(working ? 0.35 : 0);
      if (card) card.color.copy(working ? new THREE.Color("#ffffff") : this.shade(28));
    }

    // the plant sways, the clock tells the time
    this.plant.rotation.z = reduced ? 0 : Math.sin(T * 0.8) * 0.03;
    this.plant.rotation.x = reduced ? 0 : Math.sin(T * 0.6 + 1) * 0.02;
    const now = new Date();
    this.clockHands.hour.rotation.z = -((now.getHours() % 12) + now.getMinutes() / 60) * (Math.PI / 6);
    this.clockHands.minute.rotation.z = -now.getMinutes() * (Math.PI / 30);

    // hand-offs: a sheet of paper flies from Warden's desk to the next desk
    const from = this.deskPoint("warden");
    for (const [fid, f] of this.flights) {
      const k = (t - f.start) / 1.15;
      if (reduced || k >= 1) {
        if (k >= 1) this.stationOf(f.to).landAt = f.start + 1.15;
        f.mesh.visible = false;
        if (!this.props.flights.some((x) => x.id === fid)) {
          this.scene.remove(f.mesh);
          this.flights.delete(fid);
        }
        continue;
      }
      const to = this.deskPoint(f.to);
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      f.mesh.visible = k >= 0;
      f.mesh.position.lerpVectors(from, to, e);
      f.mesh.position.y += Math.sin(e * Math.PI) * 1.3;
      f.mesh.rotation.set(-Math.PI / 2 + Math.sin(k * 9) * 0.5, k * 6, Math.sin(k * 7) * 0.4);
    }

    this.drawSky(T);
    this.drawWallScreen();
  }

  private stationOf(id: AgentId): Station {
    return this.stations.find((s) => s.spot.id === id)!;
  }
  private deskPoint(id: AgentId): THREE.Vector3 {
    const st = this.stationOf(id);
    return new THREE.Vector3(DESK_X - 0.1, TOP + 0.04, -0.25).applyAxisAngle(Y, st.spot.yaw).add(new THREE.Vector3(st.spot.x, 0, st.spot.z));
  }

  private placeOverlay() {
    const v = new THREE.Vector3();
    for (const st of this.stations) {
      const id = st.spot.id;
      for (const [kind, local] of [
        ["badge", new THREE.Vector3(-0.05, 0.02, 0)],
        ["bubble", new THREE.Vector3(0.05, SEAT + 1.42, 0)],
      ] as const) {
        const el = this.els[kind][id];
        if (!el) continue;
        v.copy(local).applyAxisAngle(Y, st.spot.yaw).add(st.root.position).add(new THREE.Vector3(0, 0, 0));
        v.project(this.camera);
        const x = ((v.x + 1) / 2) * this.width;
        const y = ((1 - v.y) / 2) * this.height;
        el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
        el.style.visibility = "visible";
      }
    }
  }

  renderAt(t: number) {
    this.animate(t);
    this.renderer.shadowMap.needsUpdate = this.reduced || this.tick++ % 2 === 0;
    this.renderer.render(this.scene, this.camera);
    this.placeOverlay();
  }
  renderOnce = () => this.renderAt(this.time());

  start() {
    if (this.reduced) {
      this.renderOnce();
      return;
    }
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      if (!this.visible || document.hidden) {
        this.perf.last = 0;
        return;
      }
      this.measure();
      this.renderOnce();
    };
    this.raf = requestAnimationFrame(loop);
  }
  /** A slow device gets a lighter room: first fewer pixels and a smaller shadow map, then no shadows. */
  private measure() {
    const now = performance.now();
    const f = this.perf;
    if (f.last && f.level > 0) {
      const dt = now - f.last;
      if (dt < 250) {
        f.sum += dt;
        f.frames++;
      }
      if (f.frames === 90) {
        const avg = f.sum / f.frames;
        if (avg > 22) {
          f.level--;
          if (f.level === 1) {
            this.renderer.setPixelRatio(1);
            this.renderer.setSize(this.width, this.height, false);
            this.sun.shadow.mapSize.set(1024, 1024);
            this.sun.shadow.map?.dispose();
            this.sun.shadow.map = null;
            this.renderer.shadowMap.type = THREE.PCFShadowMap;
          } else {
            this.sun.castShadow = false;
          }
        } else f.level = 0; // fast enough: stop measuring
        f.frames = 0;
        f.sum = 0;
      }
    }
    f.last = now;
  }

  setVisible(v: boolean) {
    this.visible = v;
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.geometry) m.geometry.dispose();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      if (Array.isArray(mat)) mat.forEach((x) => x.dispose());
      else mat?.dispose();
    });
    this.glowTex.dispose();
    this.sky.tex.dispose();
    this.wallScreen.tex.dispose();
    for (const st of this.stations) st.screenTex.dispose();
    this.renderer.dispose();
  }
}

function hasWebGL(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}

export default function Room3D({
  agents,
  flights = [],
  label,
  screen,
  selected = null,
  onSelect,
}: {
  agents: Record<AgentId, RoomAgent>;
  flights?: Flight[];
  label?: string;
  screen?: Screen;
  selected?: AgentId | null;
  onSelect?: (id: AgentId) => void;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const office = useRef<Office | null>(null);
  const badges = useRef<Partial<Record<AgentId, HTMLElement | null>>>({});
  const bubbles = useRef<Partial<Record<AgentId, HTMLElement | null>>>({});
  const latest = useRef<Props>({ agents, flights, screen, selected });
  const select = useRef(onSelect);
  const [supported] = useState(hasWebGL);
  const [failed, setFailed] = useState(false);
  const [hover, setHover] = useState<AgentId | null>(null);

  useEffect(() => {
    latest.current = { agents, flights, screen, selected };
    office.current?.setProps(latest.current);
  }, [agents, flights, screen, selected]);
  useEffect(() => {
    select.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    if (!supported || !canvas.current || !wrap.current) return;
    let o: Office;
    try {
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      o = new Office(canvas.current, latest.current, { badge: badges.current, bubble: bubbles.current }, reduced);
    } catch {
      queueMicrotask(() => setFailed(true));
      return;
    }
    office.current = o;
    o.onHover = (id) => setHover(id);
    const el = wrap.current;
    const ro = new ResizeObserver(() => o.resize(el.clientWidth, el.clientHeight));
    ro.observe(el);
    o.resize(el.clientWidth, el.clientHeight);
    const io = new IntersectionObserver(([e]) => o.setVisible(e.isIntersecting));
    io.observe(el);
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const theme = () => o.applyTheme();
    mq.addEventListener("change", theme);
    const mo = new MutationObserver(theme);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
    window.__guardRoomRender = () => o.renderOnce();
    o.start();
    return () => {
      ro.disconnect();
      io.disconnect();
      mo.disconnect();
      mq.removeEventListener("change", theme);
      if (window.__guardRoomRender) delete window.__guardRoomRender;
      o.dispose();
      office.current = null;
    };
  }, [supported]);

  if (!supported || failed) return <Room agents={agents} flights={flights} label={label} screen={screen} selected={selected} onSelect={onSelect} />;

  const summary = IDS.map((a) => `${agentName(a)} ${STATE_WORD[agents[a]?.state ?? "idle"]}`).join(", ");
  const norm = (e: { clientX: number; clientY: number }) => {
    const r = wrap.current!.getBoundingClientRect();
    return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height] as const;
  };

  return (
    <div
      ref={wrap}
      className="room3d mx-auto w-full max-w-[1040px]"
      role={onSelect ? "group" : "img"}
      aria-label={label ?? `The team's office: ${summary}.`}
      style={{ cursor: hover && onSelect ? "pointer" : undefined }}
      onPointerMove={(e: ReactPointerEvent) => {
        const [x, y] = norm(e);
        office.current?.pointer(x, y);
      }}
      onPointerLeave={() => office.current?.pointer(null, null)}
      onClick={(e) => {
        if (!onSelect || (e.target as HTMLElement).closest("button")) return;
        const [x, y] = norm(e);
        const id = office.current?.pick(x, y);
        if (id) select.current?.(id);
      }}
    >
      <canvas ref={canvas} aria-hidden="true" />
      <div className="room3d-layer">
        {IDS.map((id) => {
          const a = agents[id];
          const text = a?.state === "waiting" ? (a.bubble ?? "Waiting for Uzair's yes") : a?.bubble;
          return (
            <div key={id}>
              <div className="room3d-anchor" ref={(el) => void (bubbles.current[id] = el)}>
                {text && (
                  <div className="room-bubble room3d-bubble">
                    <span style={{ borderColor: `var(--agent-${id})` }} className="block max-w-[200px] rounded-xl border bg-[var(--surface)] px-2.5 py-1.5 text-center text-[11px] leading-snug text-fg shadow-sm">
                      {text}
                    </span>
                  </div>
                )}
              </div>
              <div className="room3d-anchor" ref={(el) => void (badges.current[id] = el)}>
                {onSelect ? (
                  <button
                    type="button"
                    className="room3d-badge"
                    data-agent={id}
                    aria-pressed={selected === id}
                    aria-label={`${agentName(id)}, ${STATE_WORD[a?.state ?? "idle"]}. Show what ${agentName(id)} did`}
                    onClick={() => onSelect(id)}
                    onPointerEnter={() => setHover(id)}
                    onPointerLeave={() => setHover(null)}
                  >
                    <span className="room3d-dot" style={{ background: `var(--agent-${id})` }} aria-hidden />
                    {agentName(id)}
                  </button>
                ) : (
                  <span className="room3d-badge">
                    <span className="room3d-dot" style={{ background: `var(--agent-${id})` }} aria-hidden />
                    {agentName(id)}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
