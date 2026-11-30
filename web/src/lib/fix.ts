/** A new one-click-fix thread id (the page starts the fix and follows it under this id). */
export function newThreadId(): string {
  const b = new Uint8Array(5);
  crypto.getRandomValues(b);
  return "th-" + Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

export function fixUrl(repo: string): string {
  return `/fix/${newThreadId()}?repo=${encodeURIComponent(repo.split("/").pop() ?? repo)}`;
}
