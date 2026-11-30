"use client";

/**
 * The agents introduce themselves when someone opens the site. Browsers only allow sound
 * after the visitor has interacted with the page, so on a first visit the desk tries to start
 * the tour, and if the browser says no, the first click or key press anywhere starts it. While
 * an agent is speaking, a small player shows who it is, the caption, and a stop button, on
 * every page. Closing the prompt (or stopping) is remembered, so it never nags.
 */
import { Volume2, X } from "lucide-react";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { agentColor, agentName } from "@/lib/format";
import { useVoice } from "@/lib/voice";
import { Face } from "./Face";

const KEY = "guard-voices";

function read(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return "unavailable";
  }
}
function write(v: string) {
  try {
    localStorage.setItem(KEY, v);
  } catch {
    /* ignore */
  }
}

export function SoundPrompt() {
  const { speaking, captions, playAll, stop, touring, blocked, played } = useVoice();
  const [state, setState] = useState<"unknown" | "offer" | "done">("unknown");
  const tried = useRef(false);

  // First visit: try to start the tour right away.
  useEffect(() => {
    const seen = read();
    const t = setTimeout(() => {
      if (seen) {
        setState("done");
        return;
      }
      setState("offer");
      if (!tried.current) {
        tried.current = true;
        playAll();
      }
    }, 900);
    return () => clearTimeout(t);
  }, [playAll]);

  // Sound really came out: remember it, so the next visit is quiet. (Not when the tour merely
  // started: the browser may still refuse, and then the visitor needs the button.)
  useEffect(() => {
    if (played && state === "offer") {
      write("heard");
      const t = setTimeout(() => setState("done"), 0);
      return () => clearTimeout(t);
    }
  }, [played, state]);

  // Blocked by the browser: the first click or key press anywhere starts it.
  useEffect(() => {
    if (state !== "offer" || !blocked) return;
    const start = (e: Event) => {
      const t = e.target as HTMLElement | null;
      if (t?.closest("[data-sound-dismiss]")) return;
      playAll();
    };
    document.addEventListener("pointerdown", start, { once: true, capture: true });
    document.addEventListener("keydown", start, { once: true, capture: true });
    return () => {
      document.removeEventListener("pointerdown", start, { capture: true });
      document.removeEventListener("keydown", start, { capture: true });
    };
  }, [state, blocked, playAll]);

  // On the Floor, the intro panel shows the captions itself; the player appears once it scrolls away.
  const pathname = usePathname();
  const [panelOnScreen, setPanelOnScreen] = useState(false);
  useEffect(() => {
    const el = document.querySelector("[aria-label='Meet the team']");
    if (!el) {
      const t = setTimeout(() => setPanelOnScreen(false), 0);
      return () => clearTimeout(t);
    }
    const io = new IntersectionObserver(([e]) => setPanelOnScreen(e.isIntersecting), { threshold: 0.25 });
    io.observe(el);
    return () => io.disconnect();
  }, [pathname, speaking]);

  const caption = speaking ? captions[speaking] : null;

  if (speaking && panelOnScreen) return null;
  if (speaking) {
    const color = agentColor(speaking);
    return (
      <div role="status" aria-live="polite" className="sound-pop fixed bottom-4 right-4 z-50 w-[min(420px,calc(100vw-2rem))] rounded-2xl border border-line-strong bg-surface p-4 shadow-xl">
        <div className="flex items-start gap-3">
          <Face mood="happy" color={color} size={42} talking />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <p className="font-display text-base font-semibold">{agentName(speaking)}</p>
              <span className="sound-bars" aria-hidden style={{ color }}>
                <i />
                <i />
                <i />
                <i />
              </span>
            </div>
            {caption && <p className="mt-1 line-clamp-4 text-[13px] leading-snug text-muted">{caption.text}</p>}
          </div>
          <button
            type="button"
            data-sound-dismiss
            onClick={() => {
              stop();
              write("stopped");
            }}
            className="rounded-full border border-line-strong px-2.5 py-1 text-xs font-medium hover:bg-surface-2"
          >
            Stop
          </button>
        </div>
      </div>
    );
  }

  if (state !== "offer" || touring) return null;
  return (
    <div className="sound-pop fixed bottom-4 right-4 z-50 flex max-w-[calc(100vw-2rem)] items-center gap-1 rounded-full border border-line-strong bg-surface py-1.5 pl-1.5 pr-2 shadow-xl">
      <button
        type="button"
        onClick={playAll}
        className="flex items-center gap-2.5 rounded-full bg-fg px-4 py-2 text-sm font-medium text-bg transition hover:opacity-90"
      >
        <Volume2 size={16} aria-hidden className="sound-pulse" />
        {blocked ? "Click anywhere to hear the five agents" : "Hear the five agents introduce themselves"}
      </button>
      <button
        type="button"
        data-sound-dismiss
        aria-label="No sound, thanks"
        onClick={() => {
          write("dismissed");
          setState("done");
        }}
        className="rounded-full p-1.5 text-faint hover:bg-surface-2 hover:text-fg"
      >
        <X size={15} />
      </button>
    </div>
  );
}
