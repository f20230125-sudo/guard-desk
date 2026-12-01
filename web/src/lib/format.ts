import type { AgentId, Severity } from "./types";

export function plural(n: number, word: string, pluralWord?: string): string {
  return `${n} ${n === 1 ? word : (pluralWord ?? `${word}s`)}`;
}

export function clock(ts: string): string {
  return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

export function shortDate(ts: string): string {
  return new Date(ts).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
}

/** How long ago something happened: "just now", "4 min ago", "3 h ago", "2 d ago". */
export function ago(ts: string | null | undefined, now: number): string {
  if (!ts) return "never";
  const seconds = Math.max(0, (now - new Date(ts).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

/** "f20230125-sudo/footnote" -> "footnote" */
export function shortRepo(fullName: string): string {
  return fullName.split("/").pop() ?? fullName;
}

export type Status = "good" | "warning" | "serious" | "critical" | "neutral";

/** The CSS colour for a status mark. Marks only: the text beside them stays in ink. */
export function statusColor(status: Status): string {
  return `var(--status-${status})`;
}

export const SEVERITY_STATUS: Record<Severity, Status> = {
  critical: "critical",
  high: "serious",
  moderate: "warning",
  low: "neutral",
  unknown: "neutral",
};

export function scoreStatus(score: number): Status {
  if (score >= 85) return "good";
  if (score >= 60) return "warning";
  return "critical";
}

export function agentColor(agent: string): string {
  return ["warden", "scout", "trace", "mend", "herald"].includes(agent) ? `var(--agent-${agent})` : "var(--fg-faint)";
}

/** Display names. Ids stay fixed ("trace", "herald"); on 1 Dec 2026 the analyst became Vera and
 *  the liaison became Iris (both speak with women's voices). */
export const AGENT_NAMES: Record<string, string> = { warden: "Warden", scout: "Scout", trace: "Vera", mend: "Mend", herald: "Iris" };

export function agentName(agent: string): string {
  return agent ? (AGENT_NAMES[agent] ?? agent[0].toUpperCase() + agent.slice(1)) : "Desk";
}

export const AGENT_ORDER: AgentId[] = ["warden", "scout", "trace", "mend", "herald"];

const JUSTIFICATION: Record<string, string> = {
  vulnerable: "vulnerable",
  code_not_present: "code not present",
  code_not_reachable: "code not reachable",
  requires_configuration: "needs a configuration it does not have",
  requires_environment: "needs an environment it does not have",
};

export function justificationText(j: string): string {
  return JUSTIFICATION[j] ?? j.replaceAll("_", " ");
}

const CASE_STATUS: Record<string, string> = {
  open: "Open",
  queued: "Queued for Vera",
  analysing: "Vera is analysing",
  analysed: "Analysed",
  fixing: "Mend is verifying a fix",
  fixed_pending_review: "Waiting for Iris",
  awaiting_approval: "Waiting for you",
  blocked: "Blocked: needs a decision",
  pr_open: "Pull request open",
  approved_dry_run: "Approved (rehearsal)",
  approved_unverified: "Approved, not verified",
  not_affected: "Not affected (VEX recorded)",
  gone: "Gone (dependency changed)",
  fixed: "Fixed",
};

export function caseStatusText(s: string): string {
  return CASE_STATUS[s] ?? s.replaceAll("_", " ");
}
