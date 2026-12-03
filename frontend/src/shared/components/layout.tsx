import { motion } from "framer-motion";
import { useEffect, useState, type ReactNode } from "react";
import { cx } from "../cx";
import { useLocalStorage, useMotionSafe } from "../hooks";

export interface NavItem { to: string; label: string; icon: ReactNode; badge?: ReactNode }

type Theme = "light" | "dark" | "system";

export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useLocalStorage<Theme>("theme", "system");
  useEffect(() => {
    const el = document.documentElement;
    if (theme === "system") el.removeAttribute("data-theme"); else el.setAttribute("data-theme", theme);
  }, [theme]);
  return [theme, setTheme];
}

export function ThemeToggle() {
  const [theme, setTheme] = useTheme();
  const next: Theme = theme === "system" ? "dark" : theme === "dark" ? "light" : "system";
  const label = { light: "Light", dark: "Dark", system: "System" }[theme];
  return (
    <button type="button" onClick={() => setTheme(next)} aria-label={`Theme: ${label}. Switch to ${next}`}
      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line px-2.5 text-xs text-muted hover:bg-surface-2 hover:text-ink">
      <span aria-hidden>{theme === "dark" ? "☾" : theme === "light" ? "☀" : "◐"}</span>{label}
    </button>
  );
}

/**
 * App frame: collapsible dark sidebar, top bar, main workspace.
 * `renderLink` lets each app pass its router's NavLink without this package depending on a router.
 */
export function AppShell({ product, tagline, nav, renderLink, topbar, children }: {
  product: string;
  tagline?: string;
  nav: NavItem[];
  renderLink: (item: NavItem, collapsed: boolean) => ReactNode;
  topbar?: ReactNode;
  children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useLocalStorage("sidebar-collapsed", false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const move = useMotionSafe();

  return (
    <div className="flex min-h-screen bg-bg">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">Skip to content</a>
      {mobileOpen && <div className="fixed inset-0 z-30 bg-black/40 md:hidden" onClick={() => setMobileOpen(false)} aria-hidden />}
      <motion.aside
        aria-label="Main navigation"
        animate={{ width: collapsed ? 64 : 232 }}
        transition={move ? { type: "spring", stiffness: 380, damping: 36 } : { duration: 0 }}
        className={cx("fixed inset-y-0 left-0 z-40 flex flex-col overflow-hidden bg-nav text-nav-ink md:sticky md:top-0 md:h-screen",
          mobileOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0", "transition-transform md:transition-none")}
      >
        <div className="flex h-14 items-center gap-2.5 px-4">
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-md bg-accent text-sm font-bold text-accent-ink">{product[0]}</span>
          <motion.div animate={{ opacity: collapsed ? 0 : 1 }} className="min-w-0 whitespace-nowrap">
            <div className="truncate text-sm font-semibold text-white">{product}</div>
            {tagline && <div className="truncate text-2xs text-nav-ink/70">{tagline}</div>}
          </motion.div>
        </div>
        <nav className="flex-1 space-y-0.5 px-2 py-2" onClick={() => setMobileOpen(false)}>
          {nav.map((item) => <div key={item.to}>{renderLink(item, collapsed)}</div>)}
        </nav>
        <button type="button" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          className="mx-2 mb-3 hidden h-8 items-center justify-center rounded-md text-xs text-nav-ink hover:bg-nav-active md:flex">
          {collapsed ? "»" : "« Collapse"}
        </button>
      </motion.aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-surface/85 px-4 backdrop-blur">
          <button type="button" className="rounded-md border border-line px-2 py-1 text-sm md:hidden" onClick={() => setMobileOpen(true)}
            aria-label="Open navigation">☰</button>
          <div className="flex min-w-0 flex-1 items-center gap-3">{topbar}</div>
          <ThemeToggle />
        </header>
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 md:px-6">{children}</main>
      </div>
    </div>
  );
}

/** Sidebar link styling helper for apps' NavLink render prop. */
export function navLinkClass(active: boolean, collapsed: boolean): string {
  return cx("flex h-9 items-center gap-3 rounded-md px-2.5 text-sm transition-colors",
    active ? "bg-nav-active text-white" : "text-nav-ink hover:bg-nav-active/60 hover:text-white",
    collapsed && "justify-center px-0");
}

export function Breadcrumbs({ items }: { items: { label: string; href?: string }[] }) {
  return (
    <nav aria-label="Breadcrumb" className="min-w-0">
      <ol className="flex min-w-0 items-center gap-1.5 text-sm text-muted">
        {items.map((it, i) => (
          <li key={i} className="flex min-w-0 items-center gap-1.5">
            {i > 0 && <span aria-hidden className="text-faint">/</span>}
            {it.href && i < items.length - 1
              ? <a href={it.href} className="truncate hover:text-ink">{it.label}</a>
              : <span className={cx("truncate", i === items.length - 1 && "font-medium text-ink")} aria-current={i === items.length - 1 ? "page" : undefined}>{it.label}</span>}
          </li>
        ))}
      </ol>
    </nav>
  );
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}
