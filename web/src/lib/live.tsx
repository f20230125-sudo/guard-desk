"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";
import type { DeskEvent, Floor } from "./types";

/**
 * The desk is live: the Floor's state is read every few seconds and new log lines are
 * fetched as they are written. Polling (not a socket) because the API runs as serverless
 * functions; a quiet desk costs one small request every few seconds.
 */
type Live = {
  floor: Floor | null;
  events: DeskEvent[];
  status: "connecting" | "live" | "offline";
  refresh: () => void;
};

const LiveContext = createContext<Live>({ floor: null, events: [], status: "connecting", refresh: () => {} });

const FLOOR_EVERY = 5000;
const EVENTS_EVERY = 2500;
const KEEP = 600;

export function LiveProvider({ children }: { children: ReactNode }) {
  const [floor, setFloor] = useState<Floor | null>(null);
  const [events, setEvents] = useState<DeskEvent[]>([]);
  const [status, setStatus] = useState<Live["status"]>("connecting");
  const last = useRef(0);
  const [tick, setTick] = useState(0);

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const f = await api.floor();
        if (alive) {
          setFloor(f);
          setStatus("live");
        }
      } catch {
        if (alive) setStatus("offline");
      }
    };
    load();
    const id = setInterval(() => document.visibilityState === "visible" && load(), FLOOR_EVERY);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [tick]);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const rows = await api.events(last.current, {}, last.current ? 200 : 300);
        if (!alive || !rows.length) return;
        last.current = rows[rows.length - 1].id;
        setEvents((prev) => [...prev, ...rows].slice(-KEEP));
      } catch {
        /* the floor poll reports offline */
      }
    };
    load();
    const id = setInterval(() => document.visibilityState === "visible" && load(), EVENTS_EVERY);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [tick]);

  return <LiveContext.Provider value={{ floor, events, status, refresh }}>{children}</LiveContext.Provider>;
}

export function useLive(): Live {
  return useContext(LiveContext);
}

/** Re-render every few seconds so "2 min ago" stays true. Null before the first client render. */
export function useNow(every = 15000): number | null {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const first = setTimeout(() => setNow(Date.now()), 0);
    const id = setInterval(() => setNow(Date.now()), every);
    return () => {
      clearTimeout(first);
      clearInterval(id);
    };
  }, [every]);
  return now;
}
