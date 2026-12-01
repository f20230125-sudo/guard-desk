export type AgentId = "warden" | "scout" | "vera" | "mend" | "iris";
export const AGENTS: AgentId[] = ["warden", "scout", "vera", "mend", "iris"];

export type Severity = "critical" | "high" | "moderate" | "low" | "unknown";
export const SEVERITIES: Severity[] = ["critical", "high", "moderate", "low"];

export type AgentCardData = {
  name: string;
  role: string;
  status: "working" | "waiting" | "idle";
  text: string;
  kind?: string | null;
  at: string | null;
};

export type Approval = {
  id: string;
  thread_id: string;
  case_id: string | null;
  kind: "clarify" | "plan" | "decision" | "pull_request" | "vex";
  title: string;
  request: Record<string, unknown>;
  status: string;
  decision: Record<string, unknown> | null;
  created_at: string;
  decided_at: string | null;
};

export type Floor = {
  agents: Record<AgentId, AgentCardData>;
  posture: { score: number; mood: string; open: number; confirmed?: number; unchecked?: number; not_affected?: number; by_severity: Partial<Record<Severity, number>> };
  today: {
    runs: number;
    model_calls: number;
    cached_calls: number;
    tool_calls: number;
    github_requests: number;
    advisory_lookups: number;
    tokens_in: number;
    tokens_out: number;
  };
  approvals: Approval[];
  last_sweep: Run | null;
  auto?: { on: boolean; since: string | null };
  kev?: KevStatus | null;
  models?: { ok: number; failed: number; busy: boolean };
  activity?: { last_push_at: string | null; repo: string | null; days: number | null; mood: string; annoyed_after_days: number };
  owner: boolean;
  config: Config;
};

export type Config = {
  database: string;
  gemini: boolean;
  groq: boolean;
  openrouter: boolean;
  github_token: boolean;
  owner_passcode: boolean;
  dry_run: boolean;
  replay_only: boolean;
  faults: string[];
};

export type DeskEvent = {
  id: number;
  run_id: string;
  thread_id: string | null;
  case_id: string | null;
  at: string;
  agent: AgentId | string;
  kind: string;
  text: string;
  data: Record<string, unknown>;
  run_title?: string | null;
};

export type Run = {
  id: string;
  thread_id: string | null;
  kind: string;
  title: string;
  agent: string;
  status: "running" | "waiting" | "done" | "failed";
  started_at: string;
  finished_at: string | null;
  counts: Record<string, number>;
  where: string;
};

export type Claim = {
  text: string;
  citations: string[];
  checked?: { citation: string; ok: boolean; why: string }[];
  supported?: boolean;
};

export type Verdict = {
  status: "affected" | "not_affected";
  justification: string;
  confidence: number;
  vulnerable_code: string;
  how_used: string;
  summary: string;
  conditions: { condition: string; met: "yes" | "no" | "unknown"; citations: string[] }[];
  claims: Claim[];
  open_questions: string[];
  injection_seen: boolean;
  citation_validity?: number;
  unsupported_claims?: number;
  models?: string[];
};

/** What to do about a case (adapted from CISA's SSVC; see guard/priority.py). */
export type DecisionName = "Act" | "Attend" | "Track*" | "Track";
export type Priority = {
  decision: DecisionName;
  meaning: string;
  exploitation: "active" | "poc" | "none";
  automatable: boolean | null;
  impact: "total" | "partial" | null;
  exposure: "affected" | "not affected" | "unchecked";
  kev: { added?: string; due?: string; ransomware?: boolean; name?: string; cve?: string } | null;
  why: string[];
};
export type KevStatus = { checked_at: string; version: string; count: number; advisories: number; matched: number };

export type Case = {
  id: string;
  repo: string;
  ecosystem: string;
  package: string;
  version: string | null;
  advisory: string;
  severity: Severity;
  status: string;
  verdict: Verdict | null;
  fix: Record<string, unknown> | null;
  pr_url: string | null;
  thread_id: string | null;
  created_at: string;
  updated_at: string;
  summary?: string | null;
  epss?: number | null;
  cvss?: number | null;
  kev?: boolean;
  decision?: DecisionName;
  priority?: Priority;
  advisory_data?: { data: Record<string, unknown> } | null;
  events?: DeskEvent[];
  approvals?: Approval[];
};

export type Repo = {
  id: string;
  default_branch: string;
  checked_at: string | null;
  summary: { deps?: number; manifests?: string[]; cases?: number };
  open_by_severity: Partial<Record<Severity, number>>;
  not_affected: number;
  cases: number;
};

export type AgentRecap = {
  lines: string[];
  quiet: boolean;
  steps: number;
  model_calls: number;
  tool_calls: number;
  last_at: string | null;
};

export type Recap = {
  since: string;
  minutes: number;
  events: number;
  agents: Record<AgentId, AgentRecap>;
};

/** The team room (see guard/talk.py). */
export type TalkTurn = { agent: AgentId; text: string };
export type TalkDiscussion = {
  turns: TalkTurn[];
  to_owner: { what: string; why: string; changes: string; question: string };
  source?: "model" | "records";
};
export type TalkWaiting = {
  id: string;
  kind: "vex" | "pull_request";
  title: string;
  case_id: string | null;
  thread_id: string;
  created_at: string | null;
  body?: string | null;
  discussion: TalkDiscussion | null;
};
export type TalkMessage = { role: "user" | "agent"; agent: AgentId | null; text: string; at: string };
export type TalkData = { owner: boolean; waiting: TalkWaiting[]; messages: TalkMessage[] };
export type MemoryItem = { id: number; text: string; source: string; at: string | null };
