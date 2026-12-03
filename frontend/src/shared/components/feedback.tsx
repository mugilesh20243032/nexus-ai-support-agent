import { AnimatePresence, motion } from "framer-motion";
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, errorMessage } from "../api";
import { cx } from "../cx";
import { useMotionSafe } from "../hooks";
import { Button } from "./primitives";

export function Skeleton({ className }: { className?: string }) {
  return (
    <div aria-hidden className={cx("relative overflow-hidden rounded-md bg-surface-2", className)}>
      <div className="absolute inset-0 -translate-x-full bg-gradient-to-r from-transparent via-white/40 to-transparent [animation:shimmer_1.4s_infinite] dark:via-white/5" />
    </div>
  );
}

export function SkeletonRows({ rows = 5, cols = 4 }: { rows?: number; cols?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-2 p-4">
      {Array.from({ length: rows }).map((_, r) => (
        <div key={r} className="grid gap-3" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }).map((__, c) => <Skeleton key={c} className="h-5" />)}
        </div>
      ))}
    </div>
  );
}

export function EmptyState({ title, description, action, icon }: { title: string; description?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-line px-6 py-12 text-center">
      {icon && <div className="text-2xl text-faint" aria-hidden>{icon}</div>}
      <h3 className="text-sm font-semibold">{title}</h3>
      {description && <p className="max-w-md text-sm text-muted">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

/** Distinguishes validation, timeout, network and server errors, and offers retry where it makes sense. */
export function ErrorState({ error, onRetry, compact }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  const e = error instanceof ApiError ? error : null;
  const title = e?.isTimeout ? "That took too long" : e?.isNetwork ? "Can't reach the server"
    : e?.isValidation ? "Some input wasn't accepted" : e && e.status >= 500 ? "The server ran into a problem" : "Something went wrong";
  return (
    <div role="alert" className={cx("rounded-lg border border-danger/25 bg-danger/5 text-sm", compact ? "px-3 py-2" : "px-4 py-4")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium text-danger">{title}</p>
          <p className="mt-0.5 text-muted">{errorMessage(error)}</p>
        </div>
        {onRetry && !e?.isValidation && <Button size="sm" onClick={onRetry}>Retry</Button>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- toasts
type ToastTone = "info" | "ok" | "warn" | "danger";
interface Toast { id: number; title: string; body?: string; tone: ToastTone; sticky: boolean }
const ToastCtx = createContext<{ push: (t: Omit<Toast, "id" | "sticky"> & { sticky?: boolean }) => void } | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const n = useRef(0);
  const move = useMotionSafe();
  const dismiss = useCallback((id: number) => setToasts((xs) => xs.filter((t) => t.id !== id)), []);
  const push = useCallback((t: Omit<Toast, "id" | "sticky"> & { sticky?: boolean }) => {
    const id = ++n.current;
    // critical (danger) toasts never auto-dismiss
    const sticky = t.sticky ?? t.tone === "danger";
    setToasts((xs) => [...xs.slice(-4), { ...t, id, sticky }]);
    if (!sticky) setTimeout(() => dismiss(id), 4500);
  }, [dismiss]);
  const value = useMemo(() => ({ push }), [push]);
  const bar: Record<ToastTone, string> = { info: "bg-info", ok: "bg-ok", warn: "bg-warn", danger: "bg-danger" };
  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <AnimatePresence initial={false}>
          {toasts.map((t) => (
            <motion.div key={t.id} layout={move}
              initial={{ opacity: 0, x: move ? 24 : 0 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: move ? 24 : 0 }}
              transition={{ duration: 0.2 }}
              role={t.tone === "danger" ? "alert" : "status"}
              className="pointer-events-auto flex overflow-hidden rounded-lg border border-line bg-surface shadow-md">
              <div className={cx("w-1 shrink-0", bar[t.tone])} />
              <div className="min-w-0 flex-1 px-3 py-2.5">
                <p className="text-sm font-medium">{t.title}</p>
                {t.body && <p className="mt-0.5 text-xs text-muted">{t.body}</p>}
              </div>
              <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss notification" className="px-3 text-muted hover:text-ink">✕</button>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastCtx);
  if (!ctx) throw new Error("useToast must be used inside <ToastProvider>");
  return ctx.push;
}
