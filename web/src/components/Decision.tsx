/**
 * The decision for a case: Act, Attend, Track* or Track (adapted from CISA's SSVC). The colour
 * follows urgency and the word is always written, so colour is never the only signal.
 */
import { statusColor } from "@/lib/format";
import type { DecisionName, Priority } from "@/lib/types";

const TONE: Record<DecisionName, "critical" | "serious" | "warning" | "neutral"> = {
  Act: "critical",
  Attend: "serious",
  "Track*": "warning",
  Track: "neutral",
};

export const DECISIONS: DecisionName[] = ["Act", "Attend", "Track*", "Track"];

export function DecisionTag({ d }: { d?: DecisionName }) {
  if (!d) return null;
  const c = statusColor(TONE[d]);
  return (
    <span className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium" style={{ borderColor: c, color: d === "Track" ? "var(--fg-muted)" : c }}>
      {d}
    </span>
  );
}

export function ExploitedTag() {
  return (
    <span className="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold text-bg" style={{ background: statusColor("critical") }} title="On CISA's Known Exploited Vulnerabilities list">
      Exploited in the wild
    </span>
  );
}

/** The decision with its reasons, for the case page. */
export function DecisionPanel({ p }: { p: Priority }) {
  return (
    <section className="panel p-5" aria-labelledby="decision-h">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="decision-h" className="eyebrow">What to do</h2>
        <DecisionTag d={p.decision} />
        {p.kev && <ExploitedTag />}
      </div>
      <p className="mt-2 text-sm font-medium">{p.meaning}</p>
      <ul className="mt-3 space-y-1.5 text-sm text-muted">
        {p.why.map((w) => (
          <li key={w} className="flex gap-2">
            <span aria-hidden className="mt-2 h-1 w-1 shrink-0 rounded-full bg-[var(--fg-faint)]" />
            <span>{w}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-faint">
        Adapted from CISA&apos;s SSVC decision tree: exploitation (CISA&apos;s known-exploited list, else EPSS), whether an attack can be automated and its impact (CVSS), and whether this repository runs the code (Vera&apos;s verdict).
      </p>
    </section>
  );
}
