/**
 * A small face whose expression follows the agent's mood: happy, normal, sad (things are bad)
 * or annoyed (Scout, when nothing has been pushed to GitHub for more than ten days).
 * While the agent is speaking, its mouth opens and closes. The mouth and brows always say the
 * same as the ring colour, so colour is never the only signal.
 */
const MOUTHS: Record<string, string> = {
  happy: "M16 29q8 8 16 0",
  normal: "M18 31h12",
  sad: "M17 34q7-6 14 0",
  annoyed: "M17 32.5l14-1.5",
};

const HAIR = { vera: "#3a2a20", iris: "#5c3426" };

const BROWS: Record<string, string | null> = {
  happy: null,
  normal: null,
  sad: "M15 16l7-3M33 16l-7-3",
  annoyed: "M14 14.5l8 3M34 14.5l-8 3",
};

export function Face({ mood, color, size = 56, talking = false }: { mood: string; color: string; size?: number; talking?: boolean }) {
  const key = mood in MOUTHS ? mood : "normal";
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" role="img" aria-label={`Mood: ${key}${talking ? ", speaking" : ""}`} className="shrink-0">
      <FaceMarks mood={key} color={color} talking={talking} />
    </svg>
  );
}

/** Each face blinks and glances on its own clock: interval and offset come from a seed (the
 *  agent's colour by default), so five faces never blink in unison. */
function rhythm(seed: string) {
  let h = 0;
  for (let i = 0; i < seed.length; i++) h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  return {
    blink: { animationDuration: `${4.2 + (h % 23) / 10}s`, animationDelay: `-${(h % 47) / 10}s` },
    glance: { animationDuration: `${7.5 + ((h >> 5) % 31) / 10}s`, animationDelay: `-${((h >> 9) % 71) / 10}s` },
  };
}

/** The face itself in a 48 by 48 box, for drawing inside another SVG (the room). */
export function FaceMarks({ mood, color, talking = false, ring = 2, seed }: { mood: string; color: string; talking?: boolean; ring?: number; seed?: string }) {
  const key = mood in MOUTHS ? mood : "normal";
  const brows = BROWS[key];
  const r = rhythm(seed ?? color);
  // Vera (the analyst) and Iris (the liaison) are women: Vera wears her hair in a bun, Iris has a fringe
  const vera = /agent-trace\b/.test(color);
  const iris = /agent-herald\b/.test(color);
  return (
    <g>
      {vera && <circle cx="24" cy="4.6" r="4.6" fill={HAIR.vera} />}
      <circle cx="24" cy="24" r="22" fill="var(--surface-2)" stroke={color} strokeWidth={talking ? ring + 1 : ring} />
      {iris && <path d="M6.5 22 Q8 6.5 24 5.6 Q40 6.5 41.5 22 Q36 12.5 24 12.2 Q12 12.5 6.5 22 Z" fill={HAIR.iris} />}
      {vera && <path d="M9 15 Q14 6.8 24 6.4 Q34 6.8 39 15 Q32 10.6 24 10.5 Q16 10.6 9 15 Z" fill={HAIR.vera} />}
      <g className="face-glance" style={r.glance}>
        <g className="face-blink" style={r.blink}>
          <circle cx="18" cy="21" r="2.4" fill="var(--fg)" />
          <circle cx="30" cy="21" r="2.4" fill="var(--fg)" />
          {(vera || iris) && <path d="M15.9 19.4l-2.1-1.5M32.1 19.4l2.1-1.5" stroke="var(--fg)" strokeWidth="1.3" strokeLinecap="round" />}
        </g>
      </g>
      {brows && <path d={brows} stroke="var(--fg)" strokeWidth="1.8" strokeLinecap="round" fill="none" />}
      {talking ? (
        <ellipse cx="24" cy="31" rx="5" ry="3.2" fill="var(--fg)" className="face-talk" />
      ) : (
        <path d={MOUTHS[key]} stroke="var(--fg)" strokeWidth="2" strokeLinecap="round" fill="none" />
      )}
    </g>
  );
}
