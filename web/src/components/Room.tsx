"use client";

/**
 * The team's office: an isometric room drawn in SVG, in the site's own greys, where each agent
 * sits at a desk. Working agents type and their bubble says what they are doing; idle ones
 * breathe and have a coffee; an agent waiting for Uzair pulses. When Warden hands work over,
 * a sheet of paper flies to that desk. The room tilts a little with the pointer for depth,
 * and all of it is still when the visitor asks for reduced motion.
 */
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { agentColor, agentName } from "@/lib/format";
import type { AgentId } from "@/lib/types";
import { FaceMarks } from "./Face";

export type RoomAgent = { state: "working" | "waiting" | "idle"; mood: string; bubble?: string | null };
export type Flight = { id: number; to: AgentId };

const S = 40; // pixels per floor unit
const C = Math.cos(Math.PI / 6);
const OX = 340;
const OY = 215;
const W = 12; // room width (x), depth (y), wall height (z), in units
const D = 9;
const H = 5;

type V3 = [number, number, number];
const P = (x: number, y: number, z = 0): [number, number] => [OX + (x - y) * C * S, OY + (x + y) * 0.5 * S - z * S];
const pts = (...ps: V3[]) => ps.map(([x, y, z]) => P(x, y, z).map((n) => n.toFixed(1)).join(",")).join(" ");
const shade = (p: number) => `color-mix(in oklab, var(--fg) ${p}%, var(--bg))`;

// Planes as SVG matrices, so things on a wall or the floor can be drawn flat in room units.
const ON_BACK_WALL = `matrix(${C * S} ${0.5 * S} 0 ${-S} ${OX} ${OY})`; // (u = x, v = z) on y = 0
const ON_LEFT_WALL = `matrix(${-C * S} ${0.5 * S} 0 ${-S} ${OX} ${OY})`; // (u = y, v = z) on x = 0
const ON_FLOOR = `matrix(${C * S} ${0.5 * S} ${-C * S} ${0.5 * S} ${OX} ${OY})`; // (u = x, v = y) on z = 0

function Box({ x, y, z = 0, w, d, h, top, left, right, className, style }: { x: number; y: number; z?: number; w: number; d: number; h: number; top: string; left: string; right: string; className?: string; style?: CSSProperties }) {
  return (
    <g className={className} style={style}>
      <polygon points={pts([x, y + d, z], [x + w, y + d, z], [x + w, y + d, z + h], [x, y + d, z + h])} fill={left} />
      <polygon points={pts([x + w, y, z], [x + w, y + d, z], [x + w, y + d, z + h], [x + w, y, z + h])} fill={right} />
      <polygon points={pts([x, y, z + h], [x + w, y, z + h], [x + w, y + d, z + h], [x, y + d, z + h])} fill={top} />
    </g>
  );
}

const DESK = { w: 2.4, d: 1.1, h: 1.0 };
const STATIONS: { id: AgentId; x: number; y: number }[] = [
  { id: "scout", x: 1.0, y: 3.6 },
  { id: "warden", x: 4.6, y: 1.6 },
  { id: "mend", x: 2.2, y: 6.6 },
  { id: "trace", x: 8.0, y: 2.6 },
  { id: "herald", x: 7.6, y: 6.2 },
];
const deskTop = (id: AgentId): [number, number] => {
  const s = STATIONS.find((t) => t.id === id)!;
  return P(s.x + DESK.w / 2, s.y + DESK.d / 2, DESK.h + 0.05);
};

function Bubble({ x, y, children, tone }: { x: number; y: number; children: ReactNode; tone: string }) {
  return (
    <foreignObject x={x - 95} y={y - 74} width="190" height="66" style={{ overflow: "visible" }}>
      <div className="room-bubble" style={{ display: "flex", height: "100%", alignItems: "flex-end", justifyContent: "center" }}>
        <span
          style={{ borderColor: tone }}
          className="block max-w-[190px] rounded-xl border bg-[var(--surface)] px-2.5 py-1.5 text-center text-[10.5px] leading-snug text-fg shadow-sm"
        >
          {children}
        </span>
      </div>
    </foreignObject>
  );
}

function Prop({ id, x, y }: { id: AgentId; x: number; y: number }) {
  const z = DESK.h;
  if (id === "warden") {
    // a clipboard with the plan
    const [cx, cy] = P(x + 1.95, y + 0.55, z);
    return (
      <g transform={`translate(${cx} ${cy})`}>
        <path d="M-9 -4 L3 -10 L13 -4 L1 2 Z" fill={shade(55)} />
        <path d="M-5 -4.5 L3 -8.5 M-3 -3.2 L5 -7.2 M-1 -1.9 L7 -5.9" stroke={agentColor("warden")} strokeWidth="1.2" />
      </g>
    );
  }
  if (id === "trace") {
    // a magnifying glass
    const [cx, cy] = P(x + 1.95, y + 0.6, z);
    return (
      <g transform={`translate(${cx} ${cy - 3})`}>
        <g className="room-sway-slow">
          <ellipse cx="0" cy="0" rx="7" ry="4.5" fill="none" stroke={shade(70)} strokeWidth="2" />
          <path d="M5 3 L12 7" stroke={agentColor("trace")} strokeWidth="2.6" strokeLinecap="round" />
        </g>
      </g>
    );
  }
  if (id === "herald") {
    // a tray of letters
    return (
      <g>
        <Box x={x + 1.75} y={y + 0.3} z={z} w={0.5} d={0.6} h={0.12} top={shade(60)} left={shade(40)} right={shade(48)} />
        <Box x={x + 1.8} y={y + 0.35} z={z + 0.12} w={0.4} d={0.5} h={0.06} top={shade(85)} left={shade(70)} right={shade(75)} />
        <circle cx={P(x + 2.0, y + 0.6, z + 0.2)[0]} cy={P(x + 2.0, y + 0.6, z + 0.2)[1]} r="2.4" fill={agentColor("herald")} />
      </g>
    );
  }
  if (id === "mend") {
    // a wrench on the desk
    const [cx, cy] = P(x + 1.95, y + 0.6, z);
    return (
      <g transform={`translate(${cx} ${cy}) rotate(-25)`}>
        <rect x="-10" y="-1.6" width="16" height="3.2" rx="1.6" fill={shade(62)} />
        <circle cx="8" cy="0" r="4" fill="none" stroke={agentColor("mend")} strokeWidth="2.4" />
      </g>
    );
  }
  return null;
}

const STATE_WORD = { working: "working", waiting: "waiting for Uzair", idle: "between jobs" } as const;

function Station({
  id,
  x,
  y,
  agent,
  reduced,
  catching,
  selected,
  onSelect,
}: {
  id: AgentId;
  x: number;
  y: number;
  agent: RoomAgent;
  reduced: boolean;
  catching: boolean;
  selected: boolean;
  onSelect?: (id: AgentId) => void;
}) {
  const color = agentColor(id);
  const [bx, by] = P(x + DESK.w / 2, y - 0.3, DESK.h);
  const hx = bx;
  const hy = by - 44;
  const working = agent.state === "working";
  const waiting = agent.state === "waiting";
  const motion = reduced ? "" : working ? "room-typing" : "room-breathe";
  const [mx, my] = P(x + 0.35, y + 0.65, DESK.h);
  const [lx, ly] = P(x + 2.15, y + 0.2, DESK.h);
  const lamp = working ? "var(--live)" : waiting ? "var(--status-warning)" : shade(38);
  const [rx, ry] = P(x + DESK.w / 2, y + DESK.d / 2 - 0.3, 0);
  return (
    <g
      className={`room-station ${working ? "room-working" : waiting ? "room-waiting" : "room-idle"}`}
      role={onSelect ? "button" : undefined}
      tabIndex={onSelect ? 0 : undefined}
      aria-label={onSelect ? `${agentName(id)}, ${STATE_WORD[agent.state]}. Show what ${agentName(id)} did` : undefined}
      aria-pressed={onSelect ? selected : undefined}
      onClick={onSelect ? () => onSelect(id) : undefined}
      onKeyDown={
        onSelect
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onSelect(id);
              }
            }
          : undefined
      }
      style={onSelect ? { cursor: "pointer" } : undefined}
    >
      {/* a ring on the floor: shown on hover, on focus, and when this agent is selected */}
      <ellipse cx={rx} cy={ry} rx="78" ry="40" fill={color} opacity={selected ? 0.16 : 0} className="room-ring" stroke={color} strokeWidth={selected ? 1.5 : 0} strokeDasharray="5 4" />
      {/* the chair: a seat on a stem, and a low back */}
      <line x1={P(x + 1.2, y - 0.55, 0)[0]} y1={P(x + 1.2, y - 0.55, 0)[1]} x2={P(x + 1.2, y - 0.55, 0.55)[0]} y2={P(x + 1.2, y - 0.55, 0.55)[1]} stroke={shade(40)} strokeWidth="2.5" />
      <ellipse cx={P(x + 1.2, y - 0.55, 0)[0]} cy={P(x + 1.2, y - 0.55, 0)[1]} rx="13" ry="5" fill={shade(20)} />
      <Box x={x + 0.8} y={y - 0.95} z={0.55} w={0.8} d={0.8} h={0.1} top={shade(34)} left={shade(26)} right={shade(30)} />
      <Box x={x + 0.8} y={y - 1.0} z={0.65} w={0.8} d={0.1} h={0.95} top={shade(38)} left={shade(28)} right={shade(32)} />
      {/* the agent (hops when a task lands on its desk) */}
      <g className={catching && !reduced ? "room-catch" : ""} style={{ transformOrigin: `${bx}px ${by}px` }}>
      <g className={motion} style={{ transformOrigin: `${bx}px ${by}px` }}>
        <path d={`M${bx - 16} ${by + 6} L${bx - 16} ${by - 22} Q${bx - 16} ${by - 32} ${bx - 6} ${by - 32} L${bx + 6} ${by - 32} Q${bx + 16} ${by - 32} ${bx + 16} ${by - 22} L${bx + 16} ${by + 6} Z`} fill={color} opacity="0.85" />
        {waiting && !reduced && <circle cx={hx} cy={hy} r="21" fill="none" stroke={color} strokeWidth="2" className="room-wait" />}
        <g transform={`translate(${hx - 16} ${hy - 16}) scale(${32 / 48})`}>
          <FaceMarks mood={agent.mood} color={color} talking={working && !reduced} ring={2.5} />
        </g>
      </g>
      </g>
      {/* the desk */}
      <Box x={x} y={y} w={DESK.w} d={DESK.d} h={DESK.h} top={shade(24)} left={shade(15)} right={shade(19)} />
      {/* laptop: we see the back of its lid, with the agent's mark */}
      <Box x={x + 0.75} y={y + 0.2} z={DESK.h} w={0.9} d={0.6} h={0.04} top={shade(40)} left={shade(32)} right={shade(36)} />
      <Box x={x + 0.75} y={y + 0.16} z={DESK.h} w={0.9} d={0.06} h={0.62} top={shade(45)} left={shade(42)} right={shade(36)} />
      <circle cx={P(x + 1.2, y + 0.22, DESK.h + 0.33)[0]} cy={P(x + 1.2, y + 0.22, DESK.h + 0.33)[1]} r="3" fill={color} opacity={working ? 1 : 0.45} className={working && !reduced ? "room-glow" : ""} />
      {working && !reduced && (
        <g fill={color} fontSize="9" fontFamily="var(--font-mono, monospace)">
          {["{ }", "</>", "✓"].map((g, i) => (
            <text key={g} x={hx + 22} y={hy + 14 - i * 4} className="room-glyph" style={{ animationDelay: `${i * 0.55}s` }}>
              {g}
            </text>
          ))}
        </g>
      )}
      {/* a coffee, steaming while the agent is idle */}
      <g>
        <path d={`M${mx - 4} ${my - 8} h8 v7 q0 3 -4 3 q-4 0 -4 -3 Z`} fill={shade(70)} />
        <ellipse cx={mx} cy={my - 8} rx="4" ry="1.5" fill={shade(35)} />
        {!working && !reduced && <path d={`M${mx - 1} ${my - 11} q-3 -4 0 -7 q3 -3 0 -6`} stroke={shade(45)} strokeWidth="1.2" fill="none" className="room-steam" />}
      </g>
      <Prop id={id} x={x} y={y} />
      {/* the desk lamp says the agent's state: working, waiting for Uzair, or off */}
      <line x1={lx} y1={ly} x2={lx} y2={ly - 16} stroke={shade(45)} strokeWidth="1.6" />
      {(working || waiting) && <circle cx={lx} cy={ly - 18} r="11" fill={lamp} opacity="0.22" className={reduced ? "" : waiting ? "room-lamp-wait" : "room-lamp-on"} />}
      <circle cx={lx} cy={ly - 18} r="4" fill={lamp} />
      {(agent.bubble || waiting) && (
        <Bubble x={hx} y={hy - 18} tone={color}>
          {waiting ? (agent.bubble ?? "Waiting for Uzair's yes") : agent.bubble}
        </Bubble>
      )}
    </g>
  );
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const m = window.matchMedia("(prefers-reduced-motion: reduce)");
    const set = () => setReduced(m.matches);
    const t = setTimeout(set, 0);
    m.addEventListener("change", set);
    return () => {
      clearTimeout(t);
      m.removeEventListener("change", set);
    };
  }, []);
  return reduced;
}

function useClock(): Date | null {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    const t0 = setTimeout(() => setNow(new Date()), 0);
    const t = setInterval(() => setNow(new Date()), 30000);
    return () => {
      clearTimeout(t0);
      clearInterval(t);
    };
  }, []);
  return now;
}

export type Screen = { title: string; lines: string[] };

export function Room({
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
  const reduced = useReducedMotion();
  const now = useClock();
  const wrap = useRef<HTMLDivElement>(null);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const hour = now ? now.getHours() + now.getMinutes() / 60 : 12;
  const night = hour < 6.5 || hour > 18.5;
  const minuteAngle = now ? now.getMinutes() * 6 : 60;
  const hourAngle = now ? (now.getHours() % 12) * 30 + now.getMinutes() * 0.5 : 300;
  const summary = (Object.keys(agents) as AgentId[]).map((a) => `${agentName(a)} ${agents[a].state}`).join(", ");

  return (
    <div
      ref={wrap}
      className="room-wrap mx-auto max-w-[980px]"
      onPointerMove={(e) => {
        if (reduced || !wrap.current) return;
        const r = wrap.current.getBoundingClientRect();
        setTilt({ x: ((e.clientY - r.top) / r.height - 0.5) * -5, y: ((e.clientX - r.left) / r.width - 0.5) * 7 });
      }}
      onPointerLeave={() => setTilt({ x: 0, y: 0 })}
    >
      <svg
        viewBox="0 0 780 660"
        role={onSelect ? "group" : "img"}
        aria-label={label ?? `The team's office: ${summary}.`}
        className="room-svg block h-auto w-full"
        style={{ transform: `rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)` }}
      >
        <defs>
          <radialGradient id="lamp-glow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#ffcf8a" stopOpacity={night ? 0.32 : 0.16} />
            <stop offset="100%" stopColor="#ffcf8a" stopOpacity="0" />
          </radialGradient>
          <clipPath id="window-clip">
            <rect x="2.4" y="1.6" width="3" height="2.2" />
          </clipPath>
          <linearGradient id="sky" x1="0" y1="1" x2="0" y2="0">
            <stop offset="0%" stopColor={night ? "#1d2333" : "#cfdbe8"} />
            <stop offset="100%" stopColor={night ? "#0e1220" : "#a9bfd6"} />
          </linearGradient>
        </defs>

        {/* walls and floor */}
        <polygon points={pts([0, 0, 0], [0, D, 0], [0, D, H], [0, 0, H])} fill={shade(9)} />
        <polygon points={pts([0, 0, 0], [W, 0, 0], [W, 0, H], [0, 0, H])} fill={shade(12)} />
        <polygon points={pts([0, 0, 0], [W, 0, 0], [W, D, 0], [0, D, 0])} fill={shade(6)} />
        <g transform={ON_FLOOR} stroke={shade(10)} strokeWidth="0.025">
          {Array.from({ length: 11 }, (_, i) => (
            <line key={i} x1="0" y1={(i + 1) * 0.8} x2={W} y2={(i + 1) * 0.8} />
          ))}
        </g>
        <polyline points={pts([0, D, 0], [0, 0, 0], [W, 0, 0])} fill="none" stroke={shade(18)} strokeWidth="1.5" />

        {/* window on the left wall, with the real sky outside */}
        <g transform={ON_LEFT_WALL}>
          <rect x="2.4" y="1.6" width="3" height="2.2" fill="url(#sky)" />
          <g clipPath="url(#window-clip)">
            {night ? (
              <>
                <circle cx="4.6" cy="3.3" r="0.18" fill="#e8e6dc" />
                {[
                  [2.7, 3.5],
                  [3.1, 2.4],
                  [3.6, 3.2],
                  [4.2, 2.1],
                  [5.0, 2.6],
                  [2.9, 1.9],
                  [4.8, 3.6],
                ].map(([cx, cy], i) => (
                  <circle key={i} cx={cx} cy={cy} r="0.035" fill="#f4f1e6" className={reduced ? "" : "room-star"} style={{ animationDelay: `${i * 0.7}s` }} />
                ))}
              </>
            ) : (
              <>
                <circle cx="3.2" cy="3.2" r="0.22" fill="#fff6dc" opacity="0.8" />
                {[0, 1].map((i) => (
                  <g key={i} className={reduced ? "" : "room-cloud"} style={{ animationDelay: `${-i * 21}s` }}>
                    <ellipse cx={2.2} cy={2.4 + i * 0.7} rx="0.42" ry="0.13" fill="#ffffff" opacity="0.85" />
                    <ellipse cx={2.45} cy={2.48 + i * 0.7} rx="0.3" ry="0.12" fill="#ffffff" opacity="0.85" />
                  </g>
                ))}
              </>
            )}
          </g>
          <path d="M3.9 1.6 V3.8 M2.4 2.7 H5.4" stroke={shade(30)} strokeWidth="0.07" />
          <rect x="2.4" y="1.6" width="3" height="2.2" fill="none" stroke={shade(30)} strokeWidth="0.1" />
        </g>

        {/* a screen on the wall with the desk's real numbers */}
        {screen && (
          <g transform={ON_BACK_WALL}>
            <rect x="1.15" y="1.9" width="3.05" height="1.95" rx="0.06" fill={shade(28)} />
            <rect x="1.25" y="2.0" width="2.85" height="1.75" fill="#0f1115" />
            <g>
              <g transform="translate(1.42 3.5) scale(1 -1)" fontFamily="var(--font-martian), monospace">
                <circle cx="0.07" cy="-0.08" r="0.06" fill="var(--live)" className={reduced ? "" : "room-glow"} />
                <text x="0.2" y="0" fontSize="0.17" fill="#c9ccd3" letterSpacing="0.03">
                  {screen.title}
                </text>
                {screen.lines.slice(0, 4).map((l, i) => (
                  <text key={i} x="0" y={0.42 + i * 0.32} fontSize={i === 0 ? 0.27 : 0.17} fill={i === 0 ? "#f2f3f5" : "#9aa0ab"} fontWeight={i === 0 ? 700 : 400}>
                    {l}
                  </text>
                ))}
              </g>
            </g>
          </g>
        )}

        {/* the plan board behind Warden: the card of whoever is working lights up */}
        <g transform={ON_BACK_WALL}>
          <rect x="4.4" y="2.3" width="3.1" height="1.7" fill={shade(20)} />
          {(["scout", "trace", "mend", "herald"] as AgentId[]).map((a, i) => (
            <g key={a}>
              <rect x={4.6 + i * 0.72} y="2.55" width="0.56" height="1.2" fill={agents[a]?.state === "working" ? shade(52) : shade(32)} className={agents[a]?.state === "working" && !reduced ? "room-card-on" : ""} />
              <rect x={4.6 + i * 0.72} y="3.63" width="0.56" height="0.12" fill={agentColor(a)} />
              <rect x={4.68 + i * 0.72} y="3.2" width="0.4" height="0.05" fill={shade(55)} />
              <rect x={4.68 + i * 0.72} y="2.95" width="0.3" height="0.05" fill={shade(55)} />
            </g>
          ))}
        </g>

        {/* a clock that tells the visitor's time */}
        <g transform={ON_BACK_WALL}>
          <circle cx="10.2" cy="4.05" r="0.42" fill={shade(85)} stroke={shade(30)} strokeWidth="0.06" />
          <g transform="translate(10.2 4.05) scale(1 -1)">
            <line x1="0" y1="0" x2="0" y2="0.22" stroke={shade(20)} strokeWidth="0.06" transform={`rotate(${hourAngle})`} />
            <line x1="0" y1="0" x2="0" y2="0.33" stroke={shade(20)} strokeWidth="0.04" transform={`rotate(${minuteAngle})`} />
          </g>
        </g>

        {/* a plant in the corner */}
        <Box x={0.3} y={0.3} w={0.7} d={0.7} h={0.6} top={shade(30)} left={shade(22)} right={shade(26)} />
        <g className={reduced ? "" : "room-sway"} style={{ transformOrigin: `${P(0.65, 0.65, 0.6)[0]}px ${P(0.65, 0.65, 0.6)[1]}px` }}>
          {[-30, -10, 12, 32].map((r, i) => (
            <ellipse key={r} cx={P(0.65, 0.65, 0.6)[0]} cy={P(0.65, 0.65, 0.6)[1] - 14 - (i % 2) * 6} rx="5" ry="16" fill={i % 2 ? "#5d8a6a" : "#4c7559"} transform={`rotate(${r} ${P(0.65, 0.65, 0.6)[0]} ${P(0.65, 0.65, 0.6)[1]})`} />
          ))}
        </g>

        {/* bookshelf */}
        <Box x={9.2} y={0} w={2.1} d={0.55} h={2.9} top={shade(26)} left={shade(17)} right={shade(21)} />
        <g transform={`matrix(${C * S} ${0.5 * S} 0 ${-S} ${P(0, 0.55, 0)[0]} ${P(0, 0.55, 0)[1]})`}>
          {[0.5, 1.4, 2.3].map((sz) => (
            <g key={sz}>
              <rect x="9.25" y={sz - 0.08} width="2" height="0.06" fill={shade(30)} />
              {Array.from({ length: 9 }, (_, i) => (
                <rect key={i} x={9.32 + i * 0.21} y={sz} width="0.15" height={0.48 + ((i * 37) % 5) * 0.06} fill={shade(36 + ((i * 13) % 4) * 8)} />
              ))}
            </g>
          ))}
        </g>

        {/* a rug */}
        <g transform={ON_FLOOR}>
          <rect x="3.4" y="3.9" width="5" height="2.1" rx="0.2" fill={shade(11)} />
          <rect x="3.6" y="4.1" width="4.6" height="1.7" rx="0.15" fill="none" stroke={shade(16)} strokeWidth="0.05" />
        </g>

        {/* Scout's telescope by the window */}
        <g>
          <line x1={P(0.9, 3.1, 0)[0]} y1={P(0.9, 3.1, 0)[1]} x2={P(0.9, 3.1, 1.6)[0]} y2={P(0.9, 3.1, 1.6)[1]} stroke={shade(45)} strokeWidth="2" />
          <line x1={P(0.9, 3.1, 1.6)[0] - 14} y1={P(0.9, 3.1, 1.6)[1] - 2} x2={P(0.9, 3.1, 1.6)[0] + 6} y2={P(0.9, 3.1, 1.6)[1] + 8} stroke={agentColor("scout")} strokeWidth="5" strokeLinecap="round" />
        </g>

        {/* Mend's toolbox */}
        <Box x={1.0} y={7.6} w={0.8} d={0.5} h={0.45} top={shade(40)} left={agentColor("mend")} right={shade(30)} />

        {/* the stations, back to front */}
        {STATIONS.map((s) => (
          <Station
            key={s.id}
            id={s.id}
            x={s.x}
            y={s.y}
            agent={agents[s.id]}
            reduced={reduced}
            catching={flights.some((f) => f.to === s.id)}
            selected={selected === s.id}
            onSelect={onSelect}
          />
        ))}

        {/* name badges on each agent's chest, on top so nothing hides one */}
        {STATIONS.map((st) => {
          const [bx, by] = P(st.x + DESK.w / 2, st.y - 0.3, DESK.h);
          const [tx, ty] = [bx, by - 9];
          const wid = agentName(st.id).length * 6.6 + 22;
          return (
            <g key={st.id} transform={`translate(${tx} ${ty})`}>
              <rect x={-wid / 2} y="-11" width={wid} height="18" rx="9" fill="var(--surface)" stroke="var(--line-strong)" />
              <circle cx={-wid / 2 + 9} cy="-2" r="3" fill={agentColor(st.id)} />
              <text x="5" y="2" textAnchor="middle" fontSize="10.5" fontWeight="600" fill="var(--fg-muted)">
                {agentName(st.id)}
              </text>
            </g>
          );
        })}

        {/* Trace's floor lamp, warm light where it falls */}
        <ellipse cx={P(10.9, 2.0, 0)[0]} cy={P(10.9, 2.0, 0)[1]} rx="120" ry="60" fill="url(#lamp-glow)" className={reduced ? "" : "room-lamp"} />
        <line x1={P(10.9, 2.0, 0)[0]} y1={P(10.9, 2.0, 0)[1]} x2={P(10.9, 2.0, 2.6)[0]} y2={P(10.9, 2.0, 2.6)[1]} stroke={shade(40)} strokeWidth="2" />
        <path d={`M${P(10.9, 2.0, 2.6)[0] - 14} ${P(10.9, 2.0, 2.6)[1] + 10} L${P(10.9, 2.0, 2.6)[0] - 7} ${P(10.9, 2.0, 2.6)[1] - 6} L${P(10.9, 2.0, 2.6)[0] + 7} ${P(10.9, 2.0, 2.6)[1] - 6} L${P(10.9, 2.0, 2.6)[0] + 14} ${P(10.9, 2.0, 2.6)[1] + 10} Z`} fill={shade(70)} />

        {/* paper flying from Warden to whoever gets the next task */}
        {!reduced &&
          flights.map((f) => {
            const [fx, fy] = deskTop("warden");
            const [tx, ty] = deskTop(f.to);
            return (
              <g key={f.id} className="room-flight" style={{ "--fx": `${fx}px`, "--fy": `${fy}px`, "--tx": `${tx}px`, "--ty": `${ty}px` } as CSSProperties}>
                <rect x="-6" y="-4" width="12" height="8" rx="1" fill={shade(92)} stroke={agentColor(f.to)} strokeWidth="1.2" />
              </g>
            );
          })}
      </svg>
    </div>
  );
}
