import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AnimatePresence, MotionConfig } from "framer-motion";
import { lazy, Suspense } from "react";
import { Activity, Bot, Cpu, Eye, Gauge, Inbox as InboxIcon, LayoutDashboard, MessageSquare, ShieldCheck, Siren, Ticket, Users, Wrench } from "lucide-react";
import { BrowserRouter, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { ApiError, AppShell, Badge, EmptyState, PageTransition, Skeleton, ToastProvider, navLinkClass, type NavItem } from "../shared";
import { useApprovals, useMeta } from "../hooks/queries";
import { IdentitySwitcher } from "../nexus/ui";
import { useIsStaff, useNx } from "../nexus/queries";

// route-level code splitting: each section loads on first visit
const Approvals = lazy(() => import("../pages/Approvals"));
const Dashboard = lazy(() => import("../pages/Dashboard"));
const Inbox = lazy(() => import("../pages/Inbox"));
const TicketDetail = lazy(() => import("../pages/TicketDetail"));
const AgentOps = lazy(() => import("../pages/nexus/AgentOps"));
const ApprovalCenter = lazy(() => import("../pages/nexus/ApprovalCenter"));
const CommandCenter = lazy(() => import("../pages/nexus/CommandCenter"));
const Observability = lazy(() => import("../pages/nexus/Observability"));
const Portal = lazy(() => import("../pages/nexus/Portal"));
const Technician = lazy(() => import("../pages/nexus/Technician"));
const Workforce = lazy(() => import("../pages/nexus/Workforce"));
const Devices = lazy(() => import("../pages/nexus/Devices").then((m) => ({ default: m.Devices })));
const DeviceDetail = lazy(() => import("../pages/nexus/Devices").then((m) => ({ default: m.DeviceDetail })));
const Incidents = lazy(() => import("../pages/nexus/Incidents").then((m) => ({ default: m.Incidents })));
const IncidentDetail = lazy(() => import("../pages/nexus/Incidents").then((m) => ({ default: m.IncidentDetail })));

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

const ic = "h-4 w-4 shrink-0";

function Shell() {
  const location = useLocation();
  const approvals = useApprovals();
  const meta = useMeta();
  const staff = useIsStaff();
  const plans = useNx("pendingPlans", { refetchInterval: 10_000 });
  const pending = approvals.data?.length ?? 0;
  const pendingPlans = plans.data?.length ?? 0;
  const nav: NavItem[] = [
    { to: "/", label: "Command Center", icon: <LayoutDashboard aria-hidden className={ic} /> },
    { to: "/portal", label: "Support Portal", icon: <MessageSquare aria-hidden className={ic} /> },
    { to: "/devices", label: "Device Intelligence", icon: <Cpu aria-hidden className={ic} /> },
    { to: "/agents", label: "Agent Operations", icon: <Bot aria-hidden className={ic} /> },
    { to: "/incidents", label: "Incidents", icon: <Siren aria-hidden className={ic} /> },
    { to: "/workforce", label: "Workforce", icon: <Users aria-hidden className={ic} /> },
    { to: "/technician", label: "Technician Workspace", icon: <Wrench aria-hidden className={ic} /> },
    { to: "/remediations", label: "Approval Center", icon: <ShieldCheck aria-hidden className={ic} />,
      badge: pendingPlans ? <Badge tone="pending">{pendingPlans}</Badge> : undefined },
    { to: "/observability", label: "Observability", icon: <Eye aria-hidden className={ic} /> },
    ...(staff ? [
      { to: "/support", label: "Support desk", icon: <Gauge aria-hidden className={ic} /> },
      { to: "/tickets", label: "Ticket inbox", icon: <InboxIcon aria-hidden className={ic} /> },
      { to: "/approvals", label: "Ticket approvals", icon: <Ticket aria-hidden className={ic} />,
        badge: pending ? <Badge tone="pending">{pending}</Badge> : undefined },
    ] : []),
  ];
  return (
    <AppShell product="NEXUS AI" tagline="Autonomous IT support" nav={nav}
      topbar={<div className="flex min-w-0 flex-1 items-center justify-between gap-3">
        <span className="hidden truncate text-xs text-muted md:inline"><Activity aria-hidden className="mr-1 inline h-3.5 w-3.5 text-accent" />Model <span className="font-mono">{meta.data?.model ?? "…"}</span> · demo data is synthetic and labelled</span>
        <IdentitySwitcher />
      </div>}
      renderLink={(item, collapsed) => (
        <NavLink to={item.to} end={item.to === "/"} className={({ isActive }) => navLinkClass(isActive, collapsed)} title={collapsed ? item.label : undefined}>
          {item.icon}
          {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
          {!collapsed && item.badge}
        </NavLink>
      )}>
      <AnimatePresence mode="wait">
        <PageTransition key={location.pathname}>
          <Suspense fallback={<div className="space-y-3"><Skeleton className="h-8 w-64" /><Skeleton className="h-64" /></div>}>
          <Routes location={location}>
            <Route path="/" element={<CommandCenter />} />
            <Route path="/portal" element={<Portal />} />
            <Route path="/devices" element={<Devices />} />
            <Route path="/devices/:id" element={<DeviceDetail />} />
            <Route path="/agents" element={<AgentOps />} />
            <Route path="/incidents" element={<Incidents />} />
            <Route path="/incidents/:id" element={<IncidentDetail />} />
            <Route path="/workforce" element={<Workforce />} />
            <Route path="/technician" element={<Technician />} />
            <Route path="/remediations" element={<ApprovalCenter />} />
            <Route path="/observability" element={<Observability />} />
            <Route path="/support" element={<Dashboard />} />
            <Route path="/tickets" element={<Inbox />} />
            <Route path="/tickets/:id" element={<TicketDetail />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="*" element={<EmptyState title="Page not found" description="That page doesn't exist." />} />
          </Routes>
          </Suspense>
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
