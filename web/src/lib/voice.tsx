"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { AgentId } from "./types";

/**
 * The agents' spoken introductions. The clips were generated once with Gemini's
 * text-to-speech and are plain files, so playing them costs nothing. Browsers do not play
 * sound before a click, so nothing starts on its own.
 */
export const INTRO_ORDER: AgentId[] = ["warden", "scout", "trace", "mend", "herald"];

type Caption = { voice: string; text: string; file: string };
type Voice = {
  speaking: AgentId | null;
  captions: Partial<Record<AgentId, Caption>>;
  playOne: (agent: AgentId) => void;
  playAll: () => void;
  stop: () => void;
  touring: boolean;
  /** The browser refused to play before the visitor interacted with the page. */
  blocked: boolean;
  /** Sound has actually come out at least once in this visit. */
  played: boolean;
};

const VoiceContext = createContext<Voice>({ speaking: null, captions: {}, playOne: () => {}, playAll: () => {}, stop: () => {}, touring: false, blocked: false, played: false });

export function VoiceProvider({ children }: { children: ReactNode }) {
  const [speaking, setSpeaking] = useState<AgentId | null>(null);
  const [captions, setCaptions] = useState<Partial<Record<AgentId, Caption>>>({});
  const [touring, setTouring] = useState(false);
  const [blocked, setBlocked] = useState(false);
  const [played, setPlayed] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);
  const queue = useRef<AgentId[]>([]);

  useEffect(() => {
    fetch("/voices/captions.json")
      .then((r) => r.json())
      .then(setCaptions)
      .catch(() => {});
  }, []);

  const stop = useCallback(() => {
    queue.current = [];
    audio.current?.pause();
    setSpeaking(null);
    setTouring(false);
  }, []);

  // The "play the next clip" step lives in a ref so the audio's ended handler can call it again.
  const step = useRef<() => void>(() => {});
  useEffect(() => {
    step.current = () => {
      const agent = queue.current.shift();
      if (!agent) {
        setSpeaking(null);
        setTouring(false);
        return;
      }
      if (!audio.current) audio.current = new Audio();
      const a = audio.current;
      a.src = `/voices/${agent}.wav`;
      a.onended = () => step.current();
      a.onerror = () => step.current();
      setSpeaking(agent);
      a.play()
        .then(() => {
          setBlocked(false);
          setPlayed(true);
        })
        .catch((e: unknown) => {
          setSpeaking(null);
          setTouring(false);
          if (e instanceof DOMException && e.name === "NotAllowedError") setBlocked(true);
        });
    };
  }, []);
  const next = useCallback(() => step.current(), []);

  const playOne = useCallback(
    (agent: AgentId) => {
      audio.current?.pause();
      queue.current = [agent];
      setTouring(false);
      next();
    },
    [next],
  );

  const playAll = useCallback(() => {
    audio.current?.pause();
    queue.current = [...INTRO_ORDER];
    setTouring(true);
    next();
  }, [next]);

  useEffect(() => () => audio.current?.pause(), []);

  return <VoiceContext.Provider value={{ speaking, captions, playOne, playAll, stop, touring, blocked, played }}>{children}</VoiceContext.Provider>;
}

export function useVoice(): Voice {
  return useContext(VoiceContext);
}
