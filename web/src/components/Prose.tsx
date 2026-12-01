/**
 * A write-up from Iris (pull request or VEX text) in plain type. The models write light Markdown;
 * this shows headings, lists, `code` and **bold** as such and everything else as text, so the
 * reader never sees ### or backticks. Nothing is injected as HTML.
 */
import type { ReactNode } from "react";

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(`[^`]+`|\*\*[^*]+\*\*)/g;
  let last = 0;
  let k = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    out.push(
      tok.startsWith("`") ? (
        <code key={k++} className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[0.85em] text-fg">
          {tok.slice(1, -1)}
        </code>
      ) : (
        <strong key={k++} className="font-semibold text-fg">
          {tok.slice(2, -2)}
        </strong>
      ),
    );
    last = m.index! + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Prose({ text }: { text: string }) {
  const blocks = text.replace(/\r/g, "").split(/\n\s*\n/);
  return (
    <div className="space-y-3">
      {blocks.map((block, i) => {
        const lines = block.split("\n").filter((l) => l.trim());
        if (!lines.length) return null;
        const head = lines[0].match(/^#{1,6}\s+(.*)$/);
        if (head && lines.length === 1) {
          return (
            <p key={i} className="font-display text-base font-semibold text-fg">
              {inline(head[1])}
            </p>
          );
        }
        if (lines.every((l) => /^\s*([-*]|\d+\.)\s+/.test(l))) {
          return (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(/^\s*([-*]|\d+\.)\s+/, ""))}</li>
              ))}
            </ul>
          );
        }
        return (
          <div key={i}>
            {head && <p className="font-display text-base font-semibold text-fg">{inline(head[1])}</p>}
            <p>{inline((head ? lines.slice(1) : lines).join(" "))}</p>
          </div>
        );
      })}
    </div>
  );
}
