import Link from "next/link";
import { caseStatusText, justificationText, shortRepo, SEVERITY_STATUS } from "@/lib/format";
import type { Case } from "@/lib/types";
import { DecisionTag, ExploitedTag } from "./Decision";
import { Dot } from "./ui";

export function VerdictTag({ c }: { c: Case }) {
  if (!c.verdict) return <span className="text-xs text-faint">{caseStatusText(c.status)}</span>;
  const affected = c.verdict.status === "affected";
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted">
      <Dot status={affected ? "serious" : "good"} />
      {affected ? "Affected" : `Not affected: ${justificationText(c.verdict.justification)}`}
    </span>
  );
}

export function CaseRow({ c, compact = false }: { c: Case; compact?: boolean }) {
  return (
    <li className="border-t border-line first:border-t-0">
      <Link href={`/cases/${c.id}`} className="block px-5 py-3 transition hover:bg-surface-2">
        <p className="flex items-center gap-2 text-sm">
          <Dot status={SEVERITY_STATUS[c.severity] ?? "neutral"} />
          <span className="text-[11px] font-medium uppercase tracking-wide text-faint">{c.severity}</span>
          <span className="truncate font-mono text-xs">
            {c.package}@{c.version ?? "?"}
          </span>
          <span className="ml-auto flex shrink-0 items-center gap-1.5">
            {c.kev && <ExploitedTag />}
            <DecisionTag d={c.decision} />
          </span>
        </p>
        {!compact && c.summary && <p className="mt-1 line-clamp-2 text-sm leading-relaxed text-muted">{c.summary}</p>}
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-faint">
          <span className="font-mono">{shortRepo(c.repo)}</span>
          <span className="font-mono">{c.advisory}</span>
          <VerdictTag c={c} />
        </p>
      </Link>
    </li>
  );
}
