# Guard Desk

**Five AI agents keep my GitHub repositories safe from vulnerable dependencies, and nothing reaches GitHub without my approval.**

Live: **https://guard-desk.vercel.app** (the desk) · API: https://guard-desk-api.vercel.app/api/health
Built for THA-3 of BITS F471, *Introduction to Large Language Models* (individual work). For the evaluator, the site's **Brief** page maps every requirement of the assignment to where it can be seen working.

## The problem

A dependency scanner (Dependabot, OSV-Scanner, Trivy) flags a repository whenever an installed version falls inside an advisory's affected range. Most of those projects never run the vulnerable code: on VEX-Bench, a benchmark of real projects labelled by security experts, 71% of such alerts are "not affected". Developers drown in alerts, start ignoring them, and miss the ones that matter.

Guard Desk does what a careful engineer would: it reads the advisory and the upstream fix to learn what the vulnerable code is, checks whether the repository actually reaches it, cites the file and line, and only then plans, tests and proposes an upgrade, which the owner approves. It runs on my own GitHub repositories, live.

## The agents

| Agent | Job | Tools it decides to use |
|---|---|---|
| **Warden** (coordinator) | Turns a goal in plain words into standing orders, asks when something important is missing, writes the plan as tasks with dependencies, replans when something unexpected happens | plan validator, orders, open cases |
| **Scout** (watcher) | Reads every manifest and lockfile, looks each installed version up in the advisory databases, opens cases, ranks them against the orders. Annoyed when I have not pushed for 10 days | GitHub, OSV, GitHub advisories, EPSS, registries |
| **Vera** (analyst) | Decides whether a repository is really affected: lists the advisory's trigger conditions and checks each in the code, with citations. A critic rejects verdicts that rest on the version alone; a judge on another model reviews them, and a second independent investigation runs when she is unsure | retrieval, code search, file reading, fix diffs, reachability from entry points, who uses the package, the Go team's call graph (govulncheck), lessons from past checked verdicts, NVD |
| **Mend** (engineer) | Picks the smallest safe upgrade the orders allow, reads the release notes for breaking changes, runs the project's own build and tests in GitHub Actions; on failure tries another version | registries, release notes, semver resolver, CI |
| **Iris** (liaison) | Reviews the evidence and writes the pull request, or an OpenVEX "not affected" statement; asks the owner first | OpenVEX writer, pull request (approval-gated) |

Each agent has a voice: open the site and press **Meet the team**.

### How Vera's verdicts are checked

1. **Critic** (rules, no model): an "affected" verdict must cite the repository's own code; "not reached" must show the searches that could have found the call; a verdict that disagrees with govulncheck must explain why.
2. **Judge on another model** (GPT-OSS 120B on Groq; Vera runs on Gemini): reads only the lines she cited, the searches she ran and govulncheck's path, scores the verdict on five points and lists concrete problems. Vera checks each with her tools. The judge may sharpen the reason but cannot turn "affected" into "not affected" (or back) on its own: on the tuning cases that flipped two right answers.
3. **Jury** when she is unsure (confidence under 0.7, or the critic still unsatisfied): a second investigation starts from the fix without seeing her answer; agreement settles it, otherwise the better-evidenced answer wins.
4. **Referee**: for "not affected", one short call re-picks the reason from the five definitions; it never changes the status.
5. **Lessons**: before deciding, Vera sees the three most similar past cases with checked answers, marked as examples, not evidence. Every verdict the owner approves becomes one.

## How it meets the brief

1. **Requirement understanding**: `guard/agents/warden.py` (intake, typed orders, clarifying questions as interrupts).
2. **RAG**: `guard/rag/` (Qdrant local mode, hybrid dense + keyword search fused by RRF; a static knowledge base of CWE, OpenVEX, OWASP and SemVer; a per-case corpus of advisory, fix diff, release notes and code; a citation checker) and `guard/lessons.py` (past verdicts with checked answers, retrieved as examples).
3. **Multi-agent**: `guard/agents/` (five agents, each its own tools, state and typed answer; verdicts gate fixes; failures send work back; a judge on another model family and an independent second investigation review Vera's verdicts, `guard/agents/judge.py`).
4. **Tool calling**: `guard/tools/` (native function calling, every call logged; manifests for npm, PyPI, Go, Maven and Gradle; reachability for Python, JavaScript, Go and Java; govulncheck for Go in `guard/tools/govuln.py`).
5. **Planning and execution**: `guard/graph.py` (LangGraph: plan as data, validator, parallel dispatch, monitor, replanning with plan versions).
6. **Human in the loop**: interrupts saved in Postgres for questions, plan review, and every write; approve, edit, or reject with a reason that becomes a standing order. `write()` re-reads the approval record; `tests/test_safety.py` proves no write happens without one. Dry-run by default.
7. **Evaluation**: `guard/bench/vex.py` (VEX-Bench, expert labels, compared with version matching and the paper's agents; the 55 Go and Java cases were split before any ran, 20 for tuning and 35 held out, each run at most once (v3 on all 35; v5 on 15 before submission), `guard/bench/training.py`; every case logs its model calls and tokens) and `guard/bench/scenarios.py` (nine scenarios: ambiguous goal, changed requirements, advisory database down, model out of quota, CI failure, rejection with a reason, conflicting advisory sources, prompt injection, happy path). Results on the site's **Bench** page.

## Watch it work

- **Floor** (`/`): the five agents, the stamped log of every run, open cases, anything waiting for the owner. Press *Meet the team* and each agent introduces itself out loud.
- **Live** (`/live`): the team's office in 3D. Agents work at their laptops, take a coffee or a stretch between jobs, answer when you click them, and paper flies on every handoff; drag to turn the room, click the screen, board or shelf to open their pages. Below it, each agent's last hour in plain words (built from the log by rules, not by a model).
- **Fix a repo** (end of `/live`): pick one of my repositories and watch all five agents work on it at `/fix/<thread>`. Dry-run, three a day for visitors, and every write still needs the owner's approval.
- **Brief** (`/brief`): each requirement of the assignment mapped to where it can be seen.
- **Talk** (`/talk`): for everything waiting for the owner, the agents talk it over from the case's records and Warden says plainly what they want to do; the owner answers there. Anyone can ask the team questions; only the owner (signed in) can make them change anything, and the server enforces it. The team's memory of what the owner told them is listed here.
- **Cases and Repos**: each case carries an Act / Attend / Track* / Track decision (adapted from CISA's SSVC) and is checked against CISA's list of vulnerabilities exploited in the wild; each repository's verdicts download as an OpenVEX document.
- **Simulated auto mode** (`/live`, anyone): watch an auto-mode run without switching auto mode on.
- **Auto mode** (switch on `/live`, owner only): the team picks the repository with the most unchecked critical and high alerts every few hours and works on it without asking first (no plan review, no questions; Warden says which defaults it chose). Anything that would reach GitHub still waits for the owner's approval, and the desk says so on the Floor.

## Architecture

```
Owner ── goal, answers, approvals ──> Warden ──> LangGraph (Postgres checkpoints: dispatch, monitor, interrupts, resume)
                                         │
              ┌──────────────┬───────────┴──────┬──────────────┐
            Scout          Vera              Mend          Iris ── every write waits for the owner
              │              │                  │
            Tools: OSV, GHSA, EPSS, NVD, registries, code search, reachability, govulncheck, CVSS, semver, GitHub Actions
            Retrieval: Qdrant hybrid (CWE, OpenVEX, OWASP, advisory, fix diff, code) + citation check + lessons
                     │
            Vera's verdict ──> critic ──> judge (another model) ──> jury if unsure ──> referee for the reason
```

- **Models**: free tiers only. Gemini 3.5/3.1 Flash-Lite for most steps, a stronger Gemini Flash for Warden's planning, Gemma 4 31B and Groq as fallbacks, OpenRouter's free models last; GPT-OSS 120B on Groq is the judge. `guard/llm.py` benches a model that answers 429/503 and tries the next one; every call is cached, so recorded runs replay without spending quota.
- **Quota governor**: today's calls per model are counted from the call log; 80 are kept for the scheduled watch, and visitor-started runs and Talk are refused politely once only the reserve is left. A benchmark run stops before it reaches the reserve.
- **Hosting**: Next.js site and FastAPI API on Vercel (Hobby), Neon Postgres (free), GitHub Actions as the worker for long analyses (with Go and govulncheck installed), CI verification, the scheduled watch (every 3 hours; the API starts it if it is overdue, with an atomic claim so only one starts) and a daily read-only uptime check of the live site and API (`scripts/prodcheck.cjs`).
- **Operations**: `/api/health` reports the database, the last scheduled check, today's model budget and a `degraded` flag with the reasons; step-by-step events and model-call records older than 30 days are deleted after each scheduled check (run summaries, cases and verdicts are kept).

## Run it locally

Requirements: Python 3.12+, Node 22+, git.

```bash
git clone https://github.com/f20230125-sudo/guard-desk && cd guard-desk
python -m venv .venv && .venv/Scripts/activate      # or: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                                 # add GOOGLE_API_KEY (free from Google AI Studio); others optional
python -m uvicorn guard.api.app:app --port 8020      # the API (SQLite locally)
cd web && npm install && npm run build && npm run start   # the site on http://127.0.0.1:3020
```

Give the desk work from the command line:

```bash
python -m guard.runner goal "Check footnote for critical problems before Friday. No major upgrades."
python -m guard.runner resume <thread> '{"type": "approve"}'
python -m guard.runner sweep          # Scout's rules-only check of every repository
```

Budgets: `GUARD_MAX_LLM_CALLS` (model calls per run, default 200) and `GUARD_QUEUE_MAX` (cases Vera takes per goal, default 6) keep a run inside the free quotas; when the budget is spent the run stops and says what waits for the next one.

Set `OWNER_PASSCODE` to sign in on the site. `GUARD_DRY_RUN=1` (the default) means approving only rehearses a pull request. To use your own repositories, change `github_owner` in `guard/config.py`.

## Reproduce the results

```bash
pytest -q                                                   # 124 tests, no network or keys needed
GUARD_MAX_TARBALL_MB=500 python -m guard.bench.vex run --lang python --tag vera-v3
python -m guard.bench.vex score --tag vera-v3
python -m guard.bench.vex baselines
python -m guard.bench.summary --tag vera-v3                # writes results/vex_bench.json for the site
# Go and Java: the frozen split is results/vex/split.json; pin one model so versions are compared, not models
GUARD_ONLY_MODEL=gemini:gemini-3.5-flash-lite python -m guard.bench.vex run --lang go --tag <tag>
python -m guard.bench.training --before vera-v3-gojava --after <test tag> --dev-after <dev tag>   # results/vex_training.json
python -m guard.bench.scenarios run && python -m guard.bench.scenarios report
GUARD_FAULTS=osv_down,ci_fail python -m guard.runner goal "..."   # fault injection by hand
```

Model answers vary between runs (the same code can answer a case differently twice); the raw results of every run, with each case's model calls and tokens, are kept in `results/`. Go analysis needs Go and govulncheck installed.

## Safety

- Nothing is written to GitHub without an approval record in the database, re-read at write time; dry-run is on by default.
- Advisory text, READMEs, changelogs and web pages are treated as data: agents are told to ignore instructions in them and report them (scenario S8 tests a README that tries to give orders).
- Numbers (versions, CVSS, EPSS) come from tools, never from a model. Plans pass a deterministic validator, and a plan check underneath Warden makes sure untriaged cases are triaged once per goal and every queued case is analysed. Every run has budgets for model calls, tool calls and replans.
- A verdict must pass a critic before it is accepted (code evidence for "affected", the advisory's own workaround checked, a citation for every met condition). An answer still failing after two critiques is kept but flagged for a person, with its confidence capped at 0.5.
- Owner sign-in: a wrong passcode is limited to 10 tries an hour per address and 30 overall; signing out revokes every earlier session.
- Secrets live only in environment variables; none are in the repository.

## Limitations

- Vera runs on free, small models, and the same code can answer a case differently on two runs; on 20 or 35 cases a difference of one or two is noise. She is right far more often than version matching, but she misses vulnerable code reached indirectly through a framework (see the Bench page for every wrong case).
- Only Go has a real call graph (govulncheck), and a call path is not proof the code runs. For Python, JavaScript and Java, reachability follows imports and entry points; dynamic imports and reflection can hide a path.
- Java projects can be analysed but not yet fixed: Mend's release lookups cover npm, PyPI and Go.
- CI verification runs the project's own commands; a project without tests is verified only as far as installing and building.
- Free-tier quotas (Gemini: 500 requests a day per model) limit how many cases are analysed per day.

## Acknowledgements

**Data and services**: OSV.dev (Apache-2.0 data), GitHub Advisory Database (CC-BY-4.0), CISA Known Exploited Vulnerabilities catalog (public domain), FIRST EPSS, NIST National Vulnerability Database, MITRE CWE (CWE terms of use), OWASP Cheat Sheet Series (CC BY-SA 4.0), OpenVEX specification (Apache-2.0), Semantic Versioning 2.0.0 (CC BY 3.0), npm, PyPI and the Go module proxy, VEX-Bench by Shi et al., EMNLP 2026 (MIT licence, https://github.com/steven1518/vex-bench), govulncheck and the Go vulnerability database (BSD-3-Clause). SCARVA (Barsch et al., arXiv:2611.26131) shaped the judge.
**Models**: Google Gemini and Gemma via Google AI Studio (free tier), including Gemini text-to-speech for the agents' voices; Groq (free tier) as a fallback and for the judge; OpenRouter's free models as a last fallback.
**Libraries**: LangGraph and LangChain (MIT), Qdrant client (Apache-2.0), FastAPI, SQLAlchemy, psycopg, httpx, pydantic, packaging, Next.js, React, Tailwind CSS, lucide icons; fonts Hubot Sans, Mona Sans and Martian Mono (SIL OFL).
**Platforms**: Vercel, Neon, GitHub Actions.
**Design**: the site reuses the look of my earlier project Agent Desk. The CVSS calculator follows the FIRST CVSS v3.1 specification. Course material that shaped the design: Chip Huyen, *AI Engineering*, chapter 6 (agents: tools, planning, reflection, failure modes) and the course's Qdrant and LangGraph lectures.
Built with help from Claude (Anthropic) as a coding assistant.

## Licence

MIT.
