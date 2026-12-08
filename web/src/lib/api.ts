import type { Approval, Case, DeskEvent, Floor, MemoryItem, Recap, Repo, Run, TalkData, TalkDiscussion } from "./types";

/** The API lives behind the same origin (Next rewrites /api/* to it), so cookies just work. */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { cache: "no-store", credentials: "same-origin", ...init });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* keep the status text */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

function post<T>(path: string, body: unknown): Promise<T> {
  return call<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

export const api = {
  floor: () => call<Floor>("/api/floor"),
  events: (after = 0, filter: { thread?: string; run?: string; case?: string } = {}, limit = 200) => {
    const q = new URLSearchParams({ after: String(after), limit: String(limit) });
    for (const [k, v] of Object.entries(filter)) if (v) q.set(k, v);
    return call<DeskEvent[]>(`/api/events?${q}`);
  },
  runs: (limit = 30) => call<Run[]>(`/api/runs?limit=${limit}`),
  run: (id: string) => call<{ run: Run; events: DeskEvent[]; model_calls: Record<string, unknown>[] }>(`/api/runs/${id}`),
  cases: (status?: string, limit?: number) => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    if (limit !== undefined) q.set("limit", String(limit));
    const qs = q.toString();
    return call<Case[]>(`/api/cases${qs ? `?${qs}` : ""}`);
  },
  case: (id: string) => call<Case>(`/api/cases/${id}`),
  repos: () => call<Repo[]>("/api/repos"),
  approvals: (status = "pending") => call<Approval[]>(`/api/approvals?status=${status}`),
  thread: (id: string) => call<Record<string, unknown>>(`/api/threads/${id}`),
  orders: () => call<{ id: number; text: string; rule: Record<string, unknown>; active: boolean; created_at: string }[]>("/api/orders"),
  agent: (name: string) => call<Record<string, unknown>>(`/api/agents/${name}`),
  bench: () => call<Record<string, unknown>>("/api/bench"),
  me: () => call<{ owner: boolean }>("/api/me"),
  login: (passcode: string) => post<{ owner: boolean }>("/api/login", { passcode }),
  logout: () => post<{ owner: boolean }>("/api/logout", {}),
  goal: (text: string, review_plan = true) => post<Record<string, unknown>>("/api/goal", { text, review_plan }),
  resume: (thread: string, answer: Record<string, unknown>) => post<Record<string, unknown>>(`/api/threads/${thread}/resume`, { answer }),
  check: () => post<Record<string, unknown>>("/api/check", {}),
  recap: (minutes = 60, thread?: string) => call<Recap>(`/api/recap?minutes=${minutes}${thread ? `&thread=${thread}` : ""}`),
  fix: (repo: string, thread_id: string) => post<Record<string, unknown>>("/api/fix", { repo, thread_id }),
  auto: () => call<{ on: boolean; since: string | null; next: string | null }>("/api/auto"),
  setAuto: (on: boolean, thread_id?: string) => post<Record<string, unknown>>("/api/auto", { on, thread_id }),
  /** A simulated auto-mode run anyone can watch (dry-run, never switches auto mode on). */
  tryAuto: (thread_id: string) => post<Record<string, unknown>>("/api/auto/try", { thread_id }),
  talk: () => call<TalkData>("/api/talk"),
  discuss: (approval: string) => post<TalkDiscussion>(`/api/talk/discuss/${approval}`, {}),
  say: (message: string) => post<{ text: string; action: string; done: string | null }>("/api/talk", { message }),
  memory: () => call<MemoryItem[]>("/api/memory"),
  forget: (id: number) => call<{ forgotten: number }>(`/api/memory/${id}`, { method: "DELETE" }),
};

export const REPO_URL = "https://github.com/f20230125-sudo/guard-desk";
