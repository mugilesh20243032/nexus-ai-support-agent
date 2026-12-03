import { useSyncExternalStore } from "react";

/**
 * "Acting as" identity for the demo. The id is sent as X-Employee-Id; the server derives organization and role from its
 * own database, so switching identity here can never grant more than that person already has.
 */
const KEY = "nexus-identity";
let current: string | null = (() => {
  try { return localStorage.getItem(KEY); } catch { return null; }
})();
const listeners = new Set<() => void>();

export function getIdentity(): string | null {
  return current;
}

export function setIdentity(id: string | null): void {
  if (id === current) return;
  current = id;
  try {
    if (id) localStorage.setItem(KEY, id); else localStorage.removeItem(KEY);
  } catch { /* storage unavailable: keep in memory */ }
  listeners.forEach((l) => l());
}

export function useIdentityId(): string | null {
  return useSyncExternalStore((cb) => { listeners.add(cb); return () => listeners.delete(cb); }, getIdentity, getIdentity);
}
