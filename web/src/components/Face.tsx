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

const HAIR = { vera: "var(--hair-vera)", iris: "var(--hair-iris)" };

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
  const vera = /agent-trace\b/.test(color);
  const iris = /agent-herald\b/.test(color);
  const face = (
    <>
      <circle cx="24" cy="24" r="22" fill="var(--surface-2)" stroke={color} strokeWidth={talking ? ring + 1 : ring} />
      {/* hair over the top of the face: Vera's swept to one side, Iris's fringe with a clip */}
      {vera && <path d="M3.4 24 C3.4 11 12 3.2 24 3.2 C36 3.2 44.6 11 44.6 24 C42.5 16.5 37 11.8 30 10.6 C25 13.6 16 14.6 7.2 17.4 C5.4 19.4 4.2 21.6 3.4 24 Z" fill={HAIR.vera} />}
      {iris && <path d="M3.4 25 C3.4 11 12 3.2 24 3.2 C36 3.2 44.6 11 44.6 25 C43 18.5 39 13.6 33.5 11.6 C27.5 15.4 19 13.6 14.5 10.6 C9.4 13.2 5.6 18.4 3.4 25 Z" fill={HAIR.iris} />}
      {iris && <rect x="33.5" y="8.2" width="6.4" height="2.6" rx="1.3" transform="rotate(32 36.7 9.5)" fill={color} />}
      <g className="face-glance" style={r.glance}>
        <g className="face-blink" style={r.blink}>
          <circle cx="18" cy="23" r="2.4" fill="var(--fg)" />
          <circle cx="30" cy="23" r="2.4" fill="var(--fg)" />
          {iris && <path d="M20.6 21.9 Q18 19.6 15.4 21.9 l-1.1 -0.8 M27.4 21.9 Q30 19.6 32.6 21.9 l1.1 -0.8" stroke="var(--fg)" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" fill="none" />}
        </g>
      </g>
      {/* a soft blush */}
      <circle cx="12.6" cy="29" r="2.9" fill={color} opacity="0.22" />
      <circle cx="35.4" cy="29" r="2.9" fill={color} opacity="0.22" />
      {/* Vera's round glasses */}
      {vera && <path d="M22.6 23 a4.6 4.6 0 1 1 -9.2 0 a4.6 4.6 0 1 1 9.2 0 Z M34.6 23 a4.6 4.6 0 1 1 -9.2 0 a4.6 4.6 0 1 1 9.2 0 Z M22.6 22.4 Q24 21.3 25.4 22.4" fill="none" stroke="var(--fg)" strokeWidth="1.3" />}
      {brows && <path d={brows} transform="translate(0 2)" stroke="var(--fg)" strokeWidth="1.8" strokeLinecap="round" fill="none" />}
      {talking ? (
        <ellipse cx="24" cy="32" rx="5" ry="3.2" fill="var(--fg)" className="face-talk" />
      ) : (
        <path d={MOUTHS[key]} transform="translate(0 1.5)" stroke="var(--fg)" strokeWidth="2" strokeLinecap="round" fill="none" />
      )}
    </>
  );
  if (!vera && !iris) {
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
  // the women's faces sit a little smaller, so the hair can frame them: a bun on top for Vera,
  // long hair falling past the face for Iris
  return (
    <g>
      {iris && <path d="M5 46 C1.6 34 1.4 16 8 9 C13 3.4 35 3.4 40 9 C46.6 16 46.4 34 43 46 C40.5 47.4 37 47.4 35.5 46 L35.5 30 L12.5 30 L12.5 46 C11 47.4 7.5 47.4 5 46 Z" fill={HAIR.iris} />}
      {vera && <circle cx="24" cy="4.2" r="4.2" fill={HAIR.vera} />}
      {vera && <path d="M20.6 7.4 Q24 8.8 27.4 7.4" stroke={color} strokeWidth="1.6" strokeLinecap="round" fill="none" />}
      <g transform={vera ? "translate(24 26.5) scale(0.86) translate(-24 -24)" : "translate(24 24.5) scale(0.82) translate(-24 -24)"}>{face}</g>
    </g>
  );
}
