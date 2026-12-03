import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AnimatePresence, MotionConfig } from "framer-motion";
import { BrowserRouter, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { ApiError, AppShell, Badge, EmptyState, PageTransition, ToastProvider, navLinkClass, type NavItem } from "../shared";
import { useApprovals, useMeta } from "../hooks/queries";
import Approvals from "../pages/Approvals";
import Dashboard from "../pages/Dashboard";
import Inbox from "../pages/Inbox";
import TicketDetail from "../pages/TicketDetail";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 3_000,
      // retry transient failures (network/5xx/timeout) twice; never retry client errors
      retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500),
      refetchOnWindowFocus: false,
    },
  },
});

function Icon({ d }: { d: string }) {
  return <svg aria-hidden viewBox="0 0 24 24" className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>;
}

function Shell() {
  const location = useLocation();
  const approvals = useApprovals();
  const meta = useMeta();
  const pending = approvals.data?.length ?? 0;
  const nav: NavItem[] = [
    { to: "/", label: "Dashboard", icon: <Icon d="M3 13h8V3H3zm10 8h8V11h-8zM3 21h8v-6H3zm10-10h8V3h-8z" /> },
    { to: "/tickets", label: "Ticket inbox", icon: <Icon d="M22 12h-6l-2 3h-4l-2-3H2M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" /> },
    { to: "/approvals", label: "Approvals", icon: <Icon d="M9 12l2 2 4-4m6 2a9 9 0 1 1-18 0 9 9 0 0 1 18 0z" />,
      badge: pending ? <Badge tone="pending">{pending}</Badge> : undefined },
  ];
  return (
    <AppShell product="Support Ops" tagline="Evidence-backed triage" nav={nav}
      topbar={<span className="truncate text-xs text-muted">Model: <span className="font-mono">{meta.data?.model ?? "…"}</span> · actions run only after approval</span>}
      renderLink={(item, collapsed) => (
        <NavLink to={item.to} end={item.to === "/"} className={({ isActive }) => navLinkClass(isActive, collapsed)} title={collapsed ? item.label : undefined}>
          {item.icon}
          {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
          {!collapsed && item.badge}
        </NavLink>
      )}>
      <AnimatePresence mode="wait">
        <PageTransition key={location.pathname}>
          <Routes location={location}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/tickets" element={<Inbox />} />
            <Route path="/tickets/:id" element={<TicketDetail />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="*" element={<EmptyState title="Page not found" description="That page doesn't exist." />} />
          </Routes>
        </PageTransition>
      </AnimatePresence>
    </AppShell>
  );
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <BrowserRouter>
            <Shell />
          </BrowserRouter>
        </ToastProvider>
      </QueryClientProvider>
    </MotionConfig>
  );
}
