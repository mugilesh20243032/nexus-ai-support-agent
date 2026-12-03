import { AnimatePresence, motion } from "framer-motion";
import { Highlight, themes } from "prism-react-renderer";
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { cx } from "../cx";
import { useMotionSafe } from "../hooks";
import { EmptyState, SkeletonRows } from "./feedback";
import { inputBase } from "./primitives";

// ---------------------------------------------------------------- DataTable
export interface Column<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  sortValue?: (row: T) => string | number | null;   // enables client-side sorting on this column
  className?: string;
  align?: "left" | "right";
}

/**
 * Accessible table: sortable headers (aria-sort), expandable rows (button + aria-expanded), a brief highlight on rows
 * whose `rowVersion` changed (e.g. after a live update), skeleton + empty states.
 */
export function DataTable<T>({ rows, columns, rowKey, loading, empty, expand, onRowClick, rowVersion, caption, sort, onSortChange }: {
  rows: T[] | undefined;
  columns: Column<T>[];
  rowKey: (row: T) => string;
  loading?: boolean;
  empty?: ReactNode;
  expand?: (row: T) => ReactNode;
  onRowClick?: (row: T) => void;
  rowVersion?: (row: T) => string | number;
  caption?: string;
  sort?: { key: string; dir: "asc" | "desc" };            // controlled (server-side) sorting
  onSortChange?: (s: { key: string; dir: "asc" | "desc" }) => void;
}) {
  const [localSort, setLocalSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const move = useMotionSafe();
  const active = sort ?? localSort;

  const sorted = useMemo(() => {
    if (!rows || sort || !localSort) return rows;
    const col = columns.find((c) => c.key === localSort.key);
    if (!col?.sortValue) return rows;
    const m = localSort.dir === "asc" ? 1 : -1;
    return [...rows].sort((a, b) => {
      const x = col.sortValue!(a), y = col.sortValue!(b);
      if (x === y) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      return x < y ? -m : m;
    });
  }, [rows, columns, localSort, sort]);

  // highlight rows that changed since the last render
  const versions = useRef(new Map<string, string | number>());
  const [flash, setFlash] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!rows || !rowVersion) return;
    const changed = new Set<string>();
    for (const r of rows) {
      const k = rowKey(r), v = rowVersion(r), prev = versions.current.get(k);
      if (prev !== undefined && prev !== v) changed.add(k);
      versions.current.set(k, v);
    }
    if (changed.size) {
      setFlash(changed);
      const t = setTimeout(() => setFlash(new Set()), 1200);
      return () => clearTimeout(t);
    }
  }, [rows, rowKey, rowVersion]);

  const toggleSort = (c: Column<T>) => {
    if (!c.sortValue && !onSortChange) return;
    const next = { key: c.key, dir: active?.key === c.key && active.dir === "asc" ? "desc" as const : "asc" as const };
    if (onSortChange) onSortChange(next); else setLocalSort(next);
  };

  if (loading && !rows) return <SkeletonRows cols={Math.min(columns.length, 6)} />;
  if (!sorted?.length) return <div className="p-4">{empty ?? <EmptyState title="Nothing here yet" />}</div>;

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="border-b border-line bg-surface-2/60 text-xs text-muted">
          <tr>
            {expand && <th scope="col" className="w-8"><span className="sr-only">Expand</span></th>}
            {columns.map((c) => {
              const sortable = !!c.sortValue || !!onSortChange;
              const dir = active?.key === c.key ? active.dir : undefined;
              return (
                <th key={c.key} scope="col" aria-sort={dir ? (dir === "asc" ? "ascending" : "descending") : undefined}
                  className={cx("px-3 py-2 font-medium", c.align === "right" && "text-right", c.className)}>
                  {sortable ? (
                    <button type="button" onClick={() => toggleSort(c)} className="inline-flex items-center gap-1 hover:text-ink">
                      {c.header}<span aria-hidden className="text-faint">{dir === "asc" ? "▲" : dir === "desc" ? "▼" : "↕"}</span>
                    </button>
                  ) : c.header}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {sorted.map((r) => {
            const k = rowKey(r);
            const isOpen = open.has(k);
            return (
              <Fragment key={k}>
                <tr onClick={onRowClick ? () => onRowClick(r) : undefined}
                  className={cx("transition-colors duration-700", onRowClick && "cursor-pointer hover:bg-surface-2/60",
                    flash.has(k) && "bg-accent/10")}>
                  {expand && (
                    <td className="pl-2">
                      <button type="button" aria-expanded={isOpen} aria-label={isOpen ? "Collapse row" : "Expand row"}
                        onClick={(e) => { e.stopPropagation(); setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; }); }}
                        className="grid h-6 w-6 place-items-center rounded text-muted hover:bg-surface-2 hover:text-ink">
                        <motion.span animate={{ rotate: isOpen ? 90 : 0 }} transition={{ duration: move ? 0.15 : 0 }} aria-hidden>›</motion.span>
                      </button>
                    </td>
                  )}
                  {columns.map((c) => (
                    <td key={c.key} className={cx("px-3 py-2.5 align-middle", c.align === "right" && "text-right tabular-nums", c.className)}>{c.cell(r)}</td>
                  ))}
                </tr>
                <AnimatePresence initial={false}>
                  {expand && isOpen && (
                    <tr>
                      <td colSpan={columns.length + 1} className="p-0">
                        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                          transition={{ duration: move ? 0.2 : 0 }} className="overflow-hidden">
                          <div className="border-t border-line bg-surface-2/40 px-4 py-3">{expand(r)}</div>
                        </motion.div>
                      </td>
                    </tr>
                  )}
                </AnimatePresence>
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function SearchInput({ value, onChange, placeholder = "Search…", label = "Search" }:
  { value: string; onChange: (v: string) => void; placeholder?: string; label?: string }) {
  return (
    <div className="relative min-w-[12rem] flex-1">
      <span aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-faint">⌕</span>
      <input type="search" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder}
        className={cx(inputBase, "h-9 pl-8")} />
    </div>
  );
}

export function FilterBar({ children }: { children: ReactNode }) {
  return <div role="search" className="flex flex-wrap items-center gap-2 border-b border-line p-3">{children}</div>;
}

export function MetricCard({ label, value, hint, tone, icon }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "ok" | "warn" | "danger" | "info"; icon?: ReactNode }) {
  const t = { ok: "text-ok", warn: "text-warn", danger: "text-danger", info: "text-info" };
  return (
    <div className="flex h-full flex-col gap-1 p-4">
      <div className="flex items-center justify-between text-xs font-medium text-muted"><span>{label}</span>{icon}</div>
      <div className={cx("text-2xl font-semibold tabular-nums tracking-tight", tone && t[tone])}>{value}</div>
      {hint && <div className="text-xs text-muted">{hint}</div>}
    </div>
  );
}

export function ChartPanel({ title, children, actions, height = 260, description }:
  { title: string; children: ReactNode; actions?: ReactNode; height?: number; description?: string }) {
  return (
    <figure className="rounded-lg border border-line bg-surface shadow-sm">
      <figcaption className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div><div className="text-sm font-semibold">{title}</div>{description && <div className="text-xs text-muted">{description}</div>}</div>
        {actions}
      </figcaption>
      <div className="p-3" style={{ height }}>{children}</div>
    </figure>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" aria-label={done ? "Copied" : label}
      onClick={async () => { try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1400); } catch { /* blocked */ } }}
      className="inline-flex h-7 items-center rounded-md border border-line px-2 text-xs text-muted hover:bg-surface-2 hover:text-ink">
      {done ? "Copied ✓" : label}
    </button>
  );
}

export function CodeBlock({ code, language = "sql", title, wrap = true }: { code: string; language?: string; title?: string; wrap?: boolean }) {
  const dark = typeof document !== "undefined" && document.documentElement.getAttribute("data-theme") === "dark";
  return (
    <div className="overflow-hidden rounded-lg border border-line">
      <div className="flex items-center justify-between border-b border-line bg-surface-2/60 px-3 py-1.5 text-xs text-muted">
        <span>{title ?? language.toUpperCase()}</span><CopyButton text={code} />
      </div>
      <Highlight code={code.trim()} language={language} theme={dark ? themes.vsDark : themes.github}>
        {({ className, style, tokens, getLineProps, getTokenProps }) => (
          <pre className={cx(className, "overflow-x-auto p-3 font-mono text-[13px] leading-relaxed", wrap && "whitespace-pre-wrap break-words")}
            style={{ ...style, background: "transparent" }}>
            {tokens.map((line, i) => (
              <div key={i} {...getLineProps({ line })}>
                {line.map((token, k) => <span key={k} {...getTokenProps({ token })} />)}
              </div>
            ))}
          </pre>
        )}
      </Highlight>
    </div>
  );
}
