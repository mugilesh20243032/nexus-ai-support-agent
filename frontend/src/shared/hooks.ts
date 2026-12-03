import { useEffect, useRef, useState } from "react";
import { useReducedMotion } from "framer-motion";

/** True when the user asked for reduced motion; components swap movement for opacity-only or nothing. */
export function useMotionSafe(): boolean {
  return !useReducedMotion();
}

export type RunEvent = { seq: number; type: string; node?: string; status?: string; [k: string]: unknown };

/**
 * Subscribe to a run's server-sent events. These are real backend events persisted per node; nothing is simulated.
 * Falls back to the caller's polling (TanStack Query refetchInterval) when EventSource fails.
 */
export function useRunEvents(url: string | null, opts: { onEvent?: (e: RunEvent) => void } = {}) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [state, setState] = useState<"idle" | "connecting" | "open" | "done" | "error">("idle");
  const cb = useRef(opts.onEvent);
  cb.current = opts.onEvent;

  useEffect(() => {
    if (!url) return;
    setEvents([]);
    setState("connecting");
    const es = new EventSource(url);
    const seen = new Set<number>();
    const onAny = (msg: MessageEvent) => {
      try {
        const e = JSON.parse(msg.data) as RunEvent;
        if (typeof e.seq === "number") {
          if (seen.has(e.seq)) return;
          seen.add(e.seq);
        }
        setEvents((xs) => [...xs, e]);
        cb.current?.(e);
      } catch { /* ignore malformed frame */ }
    };
    es.onopen = () => setState("open");
    es.onmessage = onAny;
    for (const t of ["node", "status", "tool", "approval", "error", "log", "case",
      "run_started", "run_resumed", "run_failed", "run_finished", "case_started", "case_finished"]) es.addEventListener(t, onAny as EventListener);
    es.addEventListener("done", () => { setState("done"); es.close(); });
    es.addEventListener("timeout", () => { setState("error"); es.close(); });
    es.onerror = () => { if (es.readyState === EventSource.CLOSED) setState((s) => (s === "done" ? s : "error")); };
    return () => es.close();
  }, [url]);

  return { events, state };
}

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export function useLocalStorage<T>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => {
    try { const raw = localStorage.getItem(key); return raw ? (JSON.parse(raw) as T) : initial; } catch { return initial; }
  });
  const set = (x: T) => { setV(x); try { localStorage.setItem(key, JSON.stringify(x)); } catch { /* storage blocked */ } };
  return [v, set];
}
