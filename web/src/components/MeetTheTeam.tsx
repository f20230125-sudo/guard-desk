"use client";

import { Pause, Volume2, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { agentColor, agentName } from "@/lib/format";
import { useVoice } from "@/lib/voice";
import { Face } from "./Face";
import { Button } from "./ui";

/** The first thing a visitor sees: what the desk is, in one breath, and a button that lets the
 *  five agents introduce themselves out loud (with captions). */
export function MeetTheTeam() {
  const { speaking, captions, playAll, stop, touring } = useVoice();
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    try {
      if (localStorage.getItem("guard-intro-dismissed") === "1") setTimeout(() => setHidden(true), 0);
    } catch {
      /* no storage: keep showing it */
    }
  }, []);

  if (hidden && !touring) {
    return (
      <div className="flex items-center gap-3">
        <Button onClick={playAll}>
          <Volume2 size={14} aria-hidden />
          Hear the agents introduce themselves
        </Button>
      </div>
    );
  }

  const caption = speaking ? captions[speaking] : null;
  return (
    <section className="panel relative overflow-hidden p-6" aria-label="Meet the team">
      <button
        type="button"
        aria-label="Hide the introduction"
        className="absolute right-4 top-4 rounded-full p-1 text-faint hover:bg-surface-2 hover:text-fg"
        onClick={() => {
          stop();
          setHidden(true);
          try {
            localStorage.setItem("guard-intro-dismissed", "1");
          } catch {
            /* ignore */
          }
        }}
      >
        <X size={16} />
      </button>
      <p className="eyebrow">New here? Start with this</p>
      <h2 className="mt-2 max-w-[60ch] font-display text-2xl font-semibold tracking-tight">
        Five AI agents keep my GitHub repositories safe from vulnerable dependencies, and nothing reaches GitHub without my approval.
      </h2>
      <p className="mt-2 max-w-[72ch] text-sm leading-relaxed text-muted">
        Each agent has its own job, its own tools and its own voice. Press play and they introduce themselves in turn (about two minutes, with captions).
        For how the project meets each requirement of the assignment, see{" "}
        <Link href="/brief" className="underline underline-offset-4">the brief, point by point</Link>.
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {touring ? (
          <Button onClick={stop}>
            <Pause size={14} aria-hidden />
            Stop
          </Button>
        ) : (
          <Button variant="primary" onClick={playAll}>
            <Volume2 size={14} aria-hidden />
            Meet the team
          </Button>
        )}
        <div className="flex items-center gap-2" aria-hidden>
          {(["warden", "scout", "trace", "mend", "herald"] as const).map((id) => (
            <span key={id} className={`transition-opacity ${speaking && speaking !== id ? "opacity-40" : "opacity-100"}`}>
              <Face mood="normal" color={agentColor(id)} size={34} talking={speaking === id} />
            </span>
          ))}
        </div>
      </div>
      {caption && speaking && (
        <p className="mt-4 max-w-[80ch] rounded-2xl bg-sunken px-4 py-3 text-sm leading-relaxed" aria-live="polite">
          <span className="font-medium" style={{ color: agentColor(speaking) }}>{agentName(speaking)}: </span>
          {caption.text}
        </p>
      )}
    </section>
  );
}
