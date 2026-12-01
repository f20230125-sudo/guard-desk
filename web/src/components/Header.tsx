"use client";

import { ArrowUpRight, LogIn } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { REPO_URL } from "@/lib/api";
import { useLive } from "@/lib/live";
import { ThemeToggle } from "./ThemeToggle";

const STATUS_COPY = {
  connecting: { label: "Connecting", dot: "bg-faint" },
  live: { label: "Live", dot: "bg-live live-dot" },
  offline: { label: "API offline", dot: "bg-critical" },
} as const;

const NAV = [
  { href: "/", label: "Floor", also: "/runs" },
  { href: "/live", label: "Live", also: "/fix" },
  { href: "/talk", label: "Talk" },
  { href: "/brief", label: "Brief" },
  { href: "/cases", label: "Cases" },
  { href: "/repos", label: "Repos" },
  { href: "/bench", label: "Bench" },
  { href: "/team", label: "Team", also: "/agents" },
  { href: "/setup", label: "Setup" },
];

export function Header() {
  const { status, floor } = useLive();
  const pathname = usePathname();
  const s = STATUS_COPY[status];
  const dry = floor?.config.dry_run;

  return (
    <header className="sticky top-0 z-20 border-b border-line bg-bg/80 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-[1240px] items-center gap-2 px-4 sm:gap-4 sm:px-8">
        <Link href="/" className="flex shrink-0 items-center gap-3" aria-label="Guard Desk, home">
          {/* A shield with a check: the desk's mark. */}
          <svg viewBox="0 0 32 32" className="size-7" aria-hidden>
            <path d="M16 2.5 27 6.5v8.2c0 7-4.6 12.2-11 14.8C9.6 26.9 5 21.7 5 14.7V6.5z" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinejoin="round" />
            <path d="m10.8 15.8 3.6 3.6 7-7.4" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="hidden font-display text-lg font-semibold tracking-tight sm:inline">Guard Desk</span>
        </Link>

        <nav aria-label="Sections" className="no-scrollbar flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
          {NAV.map(({ href, label, also }) => {
            const active = href === "/" ? pathname === "/" || (also ? pathname.startsWith(also) : false) : pathname.startsWith(href) || (also ? pathname.startsWith(also) : false);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`shrink-0 rounded-full px-3 py-1.5 text-sm transition-colors ${active ? "bg-surface-2 text-fg" : "text-muted hover:text-fg"}`}
              >
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <span className="hidden items-center gap-2 rounded-full border border-line px-3 py-1.5 text-xs text-muted sm:flex" role="status">
            <span className={`inline-block size-2 rounded-full ${s.dot}`} aria-hidden />
            {s.label}
            {dry && status === "live" ? " · dry-run" : ""}
          </span>
          {floor?.auto?.on && (
            <Link href="/live#auto" className="hidden items-center gap-1.5 rounded-full bg-live px-3 py-1.5 text-xs font-medium text-bg md:flex" title="Auto mode is on: the team picks repositories itself; writes still need approval">
              Auto mode
            </Link>
          )}
          {floor?.owner ? (
            <span className="hidden rounded-full border border-line px-3 py-1.5 text-xs text-muted md:inline">Owner</span>
          ) : (
            <Link href="/setup#sign-in" className="flex shrink-0 items-center gap-1.5 rounded-full border border-line-strong px-3 py-1.5 text-xs font-medium transition hover:bg-surface-2">
              <LogIn size={13} aria-hidden />
              Sign in
            </Link>
          )}
          <a href={REPO_URL} target="_blank" rel="noopener noreferrer" className="hidden shrink-0 items-center gap-1.5 rounded-full border border-line-strong px-3 py-1.5 text-xs font-medium transition hover:bg-surface-2 sm:flex">
            Code
            <ArrowUpRight size={13} aria-hidden />
          </a>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
