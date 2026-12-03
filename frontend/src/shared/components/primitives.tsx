import { forwardRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes,
  type TextareaHTMLAttributes } from "react";
import { cx } from "../cx";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant; size?: Size; loading?: boolean; icon?: ReactNode;
}>(function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...rest }, ref) {
  const v: Record<Variant, string> = {
    primary: "bg-accent text-accent-ink hover:bg-accent/90 border-transparent shadow-sm",
    secondary: "bg-surface text-ink border-line hover:bg-surface-2",
    ghost: "bg-transparent text-muted border-transparent hover:bg-surface-2 hover:text-ink",
    danger: "bg-danger text-white border-transparent hover:bg-danger/90",
  };
  return (
    <button ref={ref} {...rest} disabled={disabled || loading} aria-busy={loading || undefined}
      className={cx("inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md border font-medium transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-50", size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm", v[variant], className)}>
      {loading ? <Spinner /> : icon}
      {children}
    </button>
  );
});

export function Spinner({ className }: { className?: string }) {
  return <span role="status" aria-label="Loading" className={cx("inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent", className)} />;
}

export function Card({ title, description, actions, children, className, padded = true }:
  { title?: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={cx("rounded-lg border border-line bg-surface shadow-sm", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0"><h2 className="text-sm font-semibold">{title}</h2>
            {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}</div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={padded ? "p-4" : undefined}>{children}</div>
    </section>
  );
}

export type Tone = "neutral" | "ok" | "warn" | "danger" | "info" | "pending" | "accent";
const tones: Record<Tone, string> = {
  neutral: "bg-surface-2 text-muted border-line",
  ok: "bg-ok/10 text-ok border-ok/25",
  warn: "bg-warn/10 text-warn border-warn/30",
  danger: "bg-danger/10 text-danger border-danger/25",
  info: "bg-info/10 text-info border-info/25",
  pending: "bg-pending/10 text-pending border-pending/25",
  accent: "bg-accent/10 text-accent border-accent/25",
};

export function Badge({ tone = "neutral", children, className, dot }: { tone?: Tone; children: ReactNode; className?: string; dot?: boolean }) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-xs font-medium", tones[tone], className)}>
      {dot && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

/** Maps workflow/business statuses to tones so every app colours the same state the same way. */
const STATUS_TONE: Record<string, Tone> = {
  queued: "neutral", pending: "neutral", open: "info", running: "info", in_progress: "info",
  waiting_approval: "pending", awaiting_approval: "pending", needs_review: "pending",
  completed: "ok", succeeded: "ok", success: "ok", passed: "ok", resolved: "ok", closed: "neutral", approved: "ok",
  failed: "danger", error: "danger", rejected: "danger", blocked: "danger", critical: "danger",
  high: "warn", warning: "warn", escalated: "warn", insufficient_evidence: "warn", skipped: "neutral",
  medium: "info", low: "neutral", regression: "danger",
  timeout: "warn", unavailable: "warn", cancelled: "neutral", improvement: "ok", no_significant_change: "neutral",
};

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const tone = STATUS_TONE[status.toLowerCase()] ?? "neutral";
  return <Badge tone={tone} dot>{label ?? status.replaceAll("_", " ")}</Badge>;
}

export const inputBase = "w-full rounded-md border border-line bg-surface px-3 text-sm text-ink placeholder:text-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }>(
  function Input({ className, invalid, ...rest }, ref) {
    return <input ref={ref} aria-invalid={invalid || undefined} {...rest} className={cx(inputBase, "h-9", invalid && "border-danger", className)} />;
  });

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean }>(
  function Textarea({ className, invalid, ...rest }, ref) {
    return <textarea ref={ref} aria-invalid={invalid || undefined} {...rest} className={cx(inputBase, "py-2 leading-6", invalid && "border-danger", className)} />;
  });

export function Select({ className, options, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }) {
  return (
    // an explicit width from the caller (e.g. "w-48") must win over inputBase's w-full (same specificity, CSS order decides)
    <select {...rest} className={cx(className && /(^|\s)w-/.test(className) ? inputBase.replace("w-full", "") : inputBase, "h-9 pr-8", className)}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export function Field({ label, htmlFor, hint, error, children }: { label: string; htmlFor?: string; hint?: ReactNode; error?: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="flex items-baseline justify-between text-xs font-medium text-muted">
        <span>{label}</span>{hint && <span className="font-normal">{hint}</span>}
      </label>
      {children}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, label = "Views" }:
  { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (t: T) => void; label?: string }) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex rounded-md border border-line bg-surface-2 p-0.5">
      {tabs.map((t) => (
        <button key={t.id} type="button" role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("rounded px-3 py-1.5 text-sm font-medium transition-colors",
            value === t.id ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}
