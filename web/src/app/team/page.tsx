"use client";

import { AgentCard } from "@/components/AgentCard";
import { AGENT_ORDER } from "@/lib/format";
import { useLive } from "@/lib/live";

const HOW = [
  ["Warden", "turns what you say into standing orders, asks when something that matters is missing, writes the plan as tasks with dependencies, and replans when something unexpected happens."],
  ["Scout", "reads every manifest and lockfile, looks each installed version up in OSV, opens a case per advisory, and ranks the cases against the standing orders."],
  ["Vera", "lists what has to be true for the advisory to bite, then checks each condition in the code, citing path:line, with reachability from the entry points and, for Go, the Go team's call graph. A critic rejects a verdict that rests on the version alone, a judge on another model checks what she cited, and when she is unsure a second investigation starts from the fix without seeing her answer."],
  ["Mend", "picks the smallest release outside every affected range that the orders allow, reads the release notes for breaking changes, and runs the repository's own build and tests in CI."],
  ["Iris", "reviews the evidence and writes the pull request, or the VEX statement when the repository is not affected, and asks you. Nothing reaches GitHub without that answer."],
];

export default function TeamPage() {
  const { floor } = useLive();
  return (
    <div className="flex flex-col gap-8">
      <div>
        <p className="eyebrow">The team</p>
        <h1 className="mt-2 font-display text-4xl font-bold tracking-tight sm:text-5xl">Five agents, one plan.</h1>
        <p className="mt-3 max-w-[72ch] text-sm leading-relaxed text-muted">
          Each agent has its own tools, its own part of the state and a typed answer it must submit. They pass work through the plan: Vera&apos;s verdict
          decides whether Mend works at all, a failed CI run sends Mend back to the release notes, and Iris can return a case to either of them.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {AGENT_ORDER.map((id) => (
          <AgentCard key={id} id={id} data={floor?.agents[id]} mood={id === "warden" ? (floor?.posture.mood ?? "normal") : "normal"} />
        ))}
      </div>
      <section className="panel p-6">
        <h2 className="eyebrow">Who does what</h2>
        <dl className="mt-3 flex flex-col gap-3">
          {HOW.map(([name, text]) => (
            <div key={name} className="text-sm leading-relaxed">
              <dt className="inline font-display font-semibold">{name} </dt>
              <dd className="inline text-muted">{text}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}
