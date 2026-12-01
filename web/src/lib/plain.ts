import type { AgentId, DeskEvent } from "./types";

/**
 * The speech bubbles in the office: one event, said the way a person would say it.
 * Rules only (no model), so a bubble never claims more than the log shows.
 */
const ACTION: Record<string, (target: string, to: string) => string> = {
  sweep: (t) => (t === "all" ? "Asking Scout to check every repository" : `Asking Scout to check ${short(t)}`),
  triage: () => "Asking Scout to sort the alerts",
  analyse: () => "Giving Vera an alert to investigate",
  fix: () => "Asking Mend for a safe upgrade",
  review: () => "Asking Iris to write it up",
  report: () => "Writing the summary",
};

const TOOL: Record<string, string> = {
  case_brief: "Reading the advisory",
  fix_changes: "Studying the upstream fix",
  search_evidence: "Searching the evidence",
  grep: "Searching the code",
  read_file: "Reading the code",
  find_imports: "Finding where it is used",
  dependency_declarations: "Checking the lockfile",
  repository_overview: "Getting to know the repository",
  upgrade_candidates: "Looking for a safe version",
  release_notes: "Reading the release notes",
  peer_requirements: "Checking compatibility",
  case_file: "Reading the case file",
  advisory_details: "Reading an advisory",
  open_cases: "Looking at the open cases",
  list_repositories: "Looking at the repositories",
};

function short(repo: string): string {
  return repo.split("/").pop() ?? repo;
}

export function plain(e: DeskEvent): string | null {
  const t = e.text;
  switch (e.kind) {
    case "start":
      return "Reading the request";
    case "handoff": {
      const m = t.match(/^Warden hands (\w+) of (.+) to (\w+)\.$/);
      if (m) return (ACTION[m[1]] ?? (() => `Handing ${m[1]} to ${m[3]}`))(m[2], m[3]);
      const tr = t.match(/^(?:Vera|Trace) takes (\S+) on (\S+)\.$/);
      if (tr) return `Investigating ${tr[1]} in ${short(tr[2])}`;
      if (t.includes("GitHub Actions worker")) return "Handing the heavy work to the GitHub worker";
      return null;
    }
    case "verdict":
      return t.includes(": affected") ? "Verdict: a real problem" : "Verdict: harmless here";
    case "reflect":
      return t.startsWith("Accepted after") ? "Not fully sure: flagged for Uzair" : "Double-checking my answer";
    case "plan":
      if (t.startsWith("Replanned")) return "Changing the plan";
      if (t.startsWith("Plan check")) return "Fixing a gap in the plan";
      if (t.startsWith("Plan with")) return "Writing the plan";
      return "Planning";
    case "approval":
      if (t.startsWith("Waiting for you")) return "Waiting for Uzair's yes";
      if (t.startsWith("Recorded")) return "Filed the statement";
      return "Approval updated";
    case "model":
      return t.includes("Trying the next model") || t.includes("unavailable") || t.includes("refused") ? "That model is busy; trying another" : "Thinking";
    case "submit":
      return "Finished a task";
    case "error":
      return "Hit a snag; working around it";
    case "done":
      return "All done";
    case "failed":
      return "Stopped on an error";
    case "say": {
      const n = t.match(/^Checked (\d+) repositor/);
      if (n) return `Checked ${n[1]} ${n[1] === "1" ? "repository" : "repositories"}`;
      if (t.includes("set aside")) return "Sorting the alerts by danger";
      if (/^(Queued|Triage by rule)/.test(t)) return "Picked the most urgent for Vera";
      if (t.includes("nothing to upgrade")) return "Nothing to upgrade here";
      if (e.agent === "warden" && t.length < 140) return "Understood the request";
      return null;
    }
    case "tool": {
      const name = t.match(/^(\w+)\(/)?.[1];
      if (name && TOOL[name]) return TOOL[name];
      if (t.startsWith("github:")) return "Looking at GitHub";
      if (t.startsWith("osv:") || t.startsWith("ghsa") || t.startsWith("github_advisories")) return "Checking the advisory databases";
      if (t.startsWith("Built the evidence")) return "Gathering the evidence";
      if (t.includes("empty repository")) return null;
      if (t.includes("nothing changed")) return "Nothing changed there";
      return e.agent === "mend" && t.startsWith("CI") ? "Testing the upgrade" : null;
    }
    default:
      return null;
  }
}

/** The latest thing each agent said in plain words, if it was recent enough. */
export function latestBubbles(events: DeskEvent[], now: number, withinMs = 90_000): Partial<Record<AgentId, string>> {
  const out: Partial<Record<AgentId, string>> = {};
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    const a = e.agent as AgentId;
    if (out[a] !== undefined) continue;
    if (now - new Date(e.at).getTime() > withinMs) break;
    const p = plain(e);
    if (p) out[a] = p;
  }
  return out;
}
