import Link from "next/link";
import { REPO_URL } from "@/lib/api";

export const metadata = { title: "The brief, point by point · Guard Desk" };

const CODE = (path: string) => `${REPO_URL}/blob/main/${path}`;

type Point = { n: string; title: string; asks: string; built: string[]; see: { href: string; label: string }[]; code: string[] };

const POINTS: Point[] = [
  {
    n: "1",
    title: "Requirement understanding",
    asks: "Accept natural language, understand the objective, spot missing or ambiguous information, ask follow-up questions.",
    built: [
      "Warden reads a goal in plain words (\"make my site safe before Friday, nothing major\") and turns it into typed standing orders: scope, severity threshold, dev dependencies, major upgrades, freezes, deadline.",
      "When the answer changes what the agents would do (two repositories could be \"my site\"), it asks first; otherwise it picks a default and lists it as an assumption.",
      "Orders persist: a later rejection with \"remember this\" becomes part of them.",
    ],
    see: [{ href: "/", label: "Floor: the goal box and Warden's questions" }, { href: "/setup", label: "Setup: the standing orders" }],
    code: ["guard/agents/warden.py"],
  },
  {
    n: "2",
    title: "Retrieval-augmented generation",
    asks: "A RAG pipeline over a relevant knowledge base, with references, avoiding unsupported information.",
    built: [
      "Qdrant (the vector database from the course) in local mode with hybrid search: Gemini embeddings plus keyword vectors, fused by reciprocal rank fusion.",
      "A static knowledge base (MITRE CWE, OpenVEX, OWASP dependency guidance, SemVer) and a per-case corpus built on the fly: the advisory, the upstream fix diff, release notes and the repository's own code.",
      "Every claim cites a source id or a file:line. A citation checker rejects anything the agent did not actually retrieve or read; the share of valid citations is shown on every verdict.",
      "Lessons: before deciding, Vera retrieves the three most similar past cases with checked answers, marked as examples and never as evidence. Every verdict the owner approves becomes one.",
    ],
    see: [{ href: "/cases", label: "Cases: open one to see each claim and its checked citations" }],
    code: ["guard/rag/store.py", "guard/rag/corpus.py", "guard/rag/kb.py", "guard/rag/cite.py", "guard/lessons.py"],
  },
  {
    n: "3",
    title: "Multi-agent architecture",
    asks: "At least three specialised agents with distinct responsibilities that exchange information. Different prompts alone are not enough.",
    built: [
      "Five agents, each with its own tools, its own part of the state and a typed answer it must submit: Warden (plans), Scout (watches advisories), Vera (decides exposure), Mend (upgrades and tests), Iris (pull requests and VEX statements).",
      "They depend on each other's results: Vera's verdict decides whether Mend works at all, a failed CI run sends Mend back to the release notes and Warden replans, Iris can send a case back.",
      "Independent cases are analysed in parallel.",
      "Vera's verdicts are reviewed: a judge on another model family (GPT-OSS on Groq; Vera runs on Gemini) reads what she cited and searched and lists problems she must check; when she is unsure, a second investigation starts from the fix without seeing her answer, and the better-evidenced answer wins.",
      "Before anything waits for the owner, they talk it through on the Talk page: Vera's finding, Mend on the upgrade, Iris on the write-up, Warden's recommendation.",
    ],
    see: [{ href: "/team", label: "Team" }, { href: "/talk", label: "Talk: the team's discussions" }, { href: "/", label: "Floor: the handoffs in the log" }],
    code: ["guard/agents/", "guard/agents/judge.py", "guard/graph.py"],
  },
  {
    n: "4",
    title: "Tool calling",
    asks: "At least three functional tools; the agents decide when and how to use them.",
    built: [
      "Knowledge tools: OSV and GitHub advisory databases, CISA's Known Exploited Vulnerabilities list, FIRST EPSS, NIST NVD, npm/PyPI/Go registries, release notes, code search and file reading, manifests for npm, PyPI, Go, Maven and Gradle.",
      "Analysis tools: reachability from the project's entry points (Python, JavaScript, Go, Java), who pulls a package in, and for Go the Go team's call graph (govulncheck), which gives the call path with file and line.",
      "Capability tools: a CVSS 3.x calculator, a semantic-version resolver, a plan validator, an OpenVEX writer.",
      "Action tools (approval-gated): CI verification in GitHub Actions, opening a pull request.",
      "The models call tools through native function calling; every call is logged with its arguments and timing.",
    ],
    see: [{ href: "/", label: "Floor: open any run to see every tool call" }],
    code: ["guard/tools/", "guard/tools/govuln.py", "guard/agents/vera.py"],
  },
  {
    n: "5",
    title: "Planning and execution",
    asks: "Break objectives into tasks with dependencies, track progress, decide what next, adapt when things change. Not a fixed sequence of calls.",
    built: [
      "Warden writes the plan as data: tasks with an agent, an action, a target and dependencies. A deterministic validator rejects bad plans (wrong agent, unknown case, fix before analysis, cycles); one repair round, then a rule-based fallback.",
      "LangGraph runs the plan: ready tasks are dispatched (in parallel when independent), results are tracked, and a monitor turns surprises into replanning (new cases, CI failure, a rejected approval, a tool or model outage).",
      "Each plan version and the reason for it are kept.",
    ],
    see: [{ href: "/", label: "Floor: \"Replanned (version 3) because...\"" }],
    code: ["guard/graph.py", "guard/agents/warden.py", "guard/runner.py"],
  },
  {
    n: "6",
    title: "Human in the loop",
    asks: "Review, modify or approve important decisions; feedback influences later actions; actions with external consequences need approval.",
    built: [
      "The run pauses (a real LangGraph interrupt, saved in Postgres) for: Warden's questions, plan review (approve, drop tasks, or send back with a reason), and every write.",
      "A pull request or VEX statement can be approved, edited first, or rejected with a reason that Warden replans with, and that can become a standing order.",
      "The write path re-reads the approval record from the database before touching GitHub; a test proves no write happens without one. Dry-run is on by default.",
      "Auto mode (owner's switch) lets the team pick a repository and work without questions or plan review; it never skips the write gate, and Iris says plainly what she wants to push.",
      "On the Talk page Warden explains each pending write in plain words and the owner answers there. The team tells the owner from a visitor by the sign-in, not by what anyone says: visitors get every answer, but only the owner can make them change anything or remember something.",
    ],
    see: [
      { href: "/talk", label: "Talk: decide with the team" },
      { href: "/", label: "Floor: the \"waiting for you\" cards" },
      { href: "/live#auto", label: "Live: the auto mode switch" },
      { href: "/setup", label: "Setup: the switches" },
    ],
    code: ["guard/graph.py (write, node_approve)", "guard/auto.py", "tests/test_safety.py"],
  },
  {
    n: "7",
    title: "Evaluation",
    asks: "Test with multiple scenarios: changing requirements, incomplete information, tool failures, conflicting information. Evaluate effectiveness and limitations.",
    built: [
      "VEX-Bench (EMNLP 2026): real repositories with expert labels for \"is this project really affected?\". Vera is compared with version matching (what Dependabot does) and the paper's agents.",
      "Training measured honestly: the 55 Go and Java cases were split before any of them ran, 20 for tuning and 35 held out, each run at most once (v3 on all 35; v5 on 15 before submission), with the split's hash committed. Every case logs its model calls and tokens: all of it on free tiers, at $0.",
      "A scenario suite on the real repositories: an ambiguous goal, the owner changing the requirements, the advisory database down, the main model out of quota, CI failing, the owner rejecting with a reason, conflicting advisory sources, and a prompt injection hidden in a README.",
      "Limitations are stated next to the numbers, including where Vera is wrong.",
    ],
    see: [{ href: "/bench", label: "Bench: every number and every case" }],
    code: ["guard/bench/vex.py", "guard/bench/training.py", "guard/bench/scenarios.py"],
  },
];

const DELIVERABLES = [
  ["Technical documentation", "The PDF report: problem, users, design, agents, RAG, tools, planning, evaluation, limitations, acknowledgements."],
  ["Source code", "The GitHub repository with the README, setup and how to reproduce every result."],
  ["Deployment", "This site and its API, both live."],
  ["Demonstration", "The recorded walkthrough, and this site, where every step of every run is visible."],
];

function Diagram() {
  const box = "fill-[var(--surface)] stroke-[var(--line-strong)]";
  return (
    <svg viewBox="0 0 860 330" className="w-full" role="img" aria-label="Architecture: the owner talks to Warden; Warden plans tasks for Scout, Vera, Mend and Iris; they use tools, retrieval and GitHub; writes pass through the owner's approval.">
      <defs>
        <marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 10 5 0 10z" fill="var(--fg-muted)" />
        </marker>
      </defs>
      <g fontFamily="var(--font-sans)" fontSize="13" fill="var(--fg)">
        <rect x="20" y="20" width="150" height="56" rx="14" className={box} />
        <text x="95" y="44" textAnchor="middle" fontWeight="600">Owner</text>
        <text x="95" y="62" textAnchor="middle" fill="var(--fg-muted)" fontSize="11">goal, answers, approvals</text>

        <rect x="250" y="20" width="200" height="56" rx="14" className={box} stroke="var(--agent-warden)" />
        <text x="350" y="44" textAnchor="middle" fontWeight="600">Warden</text>
        <text x="350" y="62" textAnchor="middle" fill="var(--fg-muted)" fontSize="11">orders, plan, validate, replan</text>

        <rect x="530" y="20" width="310" height="56" rx="14" className={box} />
        <text x="685" y="44" textAnchor="middle" fontWeight="600">LangGraph + Postgres checkpoints</text>
        <text x="685" y="62" textAnchor="middle" fill="var(--fg-muted)" fontSize="11">dispatch, monitor, interrupts, resume</text>

        {[
          ["Scout", "sweep, triage", "scout", 20],
          ["Vera", "verdict + judge review", "vera", 235],
          ["Mend", "upgrade + CI", "mend", 450],
          ["Iris", "PR or VEX", "iris", 665],
        ].map(([name, sub, id, x]) => (
          <g key={name as string}>
            <rect x={x as number} y="140" width="175" height="56" rx="14" className={box} stroke={`var(--agent-${id})`} />
            <text x={(x as number) + 87} y="164" textAnchor="middle" fontWeight="600">{name}</text>
            <text x={(x as number) + 87} y="182" textAnchor="middle" fill="var(--fg-muted)" fontSize="11">{sub}</text>
          </g>
        ))}

        <rect x="20" y="255" width="390" height="56" rx="14" className={box} />
        <text x="215" y="279" textAnchor="middle" fontWeight="600">Tools</text>
        <text x="215" y="297" textAnchor="middle" fill="var(--fg-muted)" fontSize="11">OSV, GHSA, EPSS, NVD, registries, code search, govulncheck, CVSS</text>

        <rect x="450" y="255" width="390" height="56" rx="14" className={box} />
        <text x="645" y="279" textAnchor="middle" fontWeight="600">Retrieval (Qdrant hybrid) + citation check</text>
        <text x="645" y="297" textAnchor="middle" fill="var(--fg-muted)" fontSize="11">CWE, OpenVEX, OWASP, advisory, fix diff, code, lessons</text>
      </g>
      <g stroke="var(--fg-muted)" strokeWidth="1.5" fill="none">
        <path d="M170 48h76" markerEnd="url(#a)" />
        <path d="M450 48h76" markerEnd="url(#a)" />
        <path d="M350 76v30H107v30" markerEnd="url(#a)" />
        <path d="M350 106h-28v30" markerEnd="url(#a)" />
        <path d="M350 106h187v30" markerEnd="url(#a)" />
        <path d="M350 106h402v30" markerEnd="url(#a)" />
        <path d="M195 196v55" markerEnd="url(#a)" />
        <path d="M322 196v55" markerEnd="url(#a)" />
        <path d="M537 196v55" markerEnd="url(#a)" />
        <path d="M752 140V98H95V80" strokeDasharray="5 4" markerEnd="url(#a)" />
      </g>
      <text x="430" y="94" fontSize="11" fill="var(--fg-muted)" fontFamily="var(--font-sans)">every write waits for the owner</text>
    </svg>
  );
}

export default function BriefPage() {
  return (
    <div className="flex flex-col gap-8">
      <div>
        <p className="eyebrow">THA-3, BITS F471 · for the evaluator</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">The brief, point by point.</h1>
        <p className="mt-3 max-w-[76ch] text-sm leading-relaxed text-muted">
          The problem: a scanner like Dependabot flags every dependency whose version falls in an advisory&apos;s range, but most of those
          projects never run the vulnerable code (on VEX-Bench, 71% are not affected). Developers drown in alerts and start ignoring them. Guard Desk
          is a team of agents that decides, with evidence, whether a repository is really exposed, and fixes only what matters, with the owner&apos;s
          approval. It runs on my own GitHub repositories.
        </p>
      </div>

      <section className="panel p-6">
        <h2 className="eyebrow">Architecture</h2>
        <div className="mt-4">
          <Diagram />
        </div>
      </section>

      <div className="flex flex-col gap-4">
        {POINTS.map((p) => (
          <section key={p.n} className="panel p-6">
            <div className="flex flex-wrap items-baseline gap-3">
              <span className="tabular font-display text-3xl font-bold text-faint">{p.n}</span>
              <h2 className="font-display text-xl font-semibold tracking-tight">{p.title}</h2>
            </div>
            <p className="mt-2 text-sm italic text-muted">The brief asks: {p.asks}</p>
            <ul className="mt-3 flex list-disc flex-col gap-2 pl-5 text-sm leading-relaxed">
              {p.built.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
            <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm">
              <span className="text-faint">See it:</span>
              {p.see.map((s) => (
                <Link key={s.label} href={s.href} className="underline underline-offset-4">
                  {s.label}
                </Link>
              ))}
            </p>
            <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm">
              <span className="text-faint">Code:</span>
              {p.code.map((c) => (
                <a key={c} href={CODE(c.split(" ")[0])} target="_blank" rel="noopener noreferrer" className="font-mono text-xs underline underline-offset-4">
                  {c}
                </a>
              ))}
            </p>
          </section>
        ))}
      </div>

      <section className="panel p-6">
        <h2 className="eyebrow">What was submitted</h2>
        <dl className="mt-3 flex flex-col gap-3 text-sm">
          {DELIVERABLES.map(([k, v]) => (
            <div key={k}>
              <dt className="inline font-semibold">{k}: </dt>
              <dd className="inline text-muted">{v}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-4 text-xs text-faint">
          Built with LangGraph, LangChain, Qdrant, FastAPI, Next.js, Neon Postgres, Vercel and GitHub Actions. Models: Google Gemini and Gemma on the
          free tier, Groq as a fallback. Data: OSV, GitHub Advisory Database, CISA KEV, FIRST EPSS, NIST NVD, MITRE CWE, OWASP, OpenVEX, VEX-Bench (MIT).
        </p>
      </section>
    </div>
  );
}
