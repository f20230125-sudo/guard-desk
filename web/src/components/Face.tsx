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
  return (
    <g>
      <circle cx="24" cy="24" r="22" fill="var(--surface-2)" stroke={color} strokeWidth={talking ? ring + 1 : ring} />
      <g className="face-glance" style={r.glance}>
        <g className="face-blink" style={r.blink}>
          <circle cx="18" cy="21" r="2.4" fill="var(--fg)" />
          <circle cx="30" cy="21" r="2.4" fill="var(--fg)" />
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
