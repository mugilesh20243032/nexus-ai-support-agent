import { BadgeCheck, BadgeX } from "lucide-react";
import { ApiError, Badge, ErrorState, Select, Skeleton, useToast } from "../../shared";
import { label } from "../../app/format";
import { nexusApi } from "../../services/nexus";
import { useIsStaff, useMe, useNx, useNxMutation } from "../../nexus/queries";
import { PageTitle, Panel, RoleGate, SimTag } from "../../nexus/ui";
import type { Engineer } from "../../types/nexus";

export default function Workforce() {
  const staff = useIsStaff();
  const engineers = useNx("engineers", { enabled: staff, refetchInterval: 15_000 });
  const load = useNx("engineerLoad", { enabled: staff, refetchInterval: 15_000 });
  const byId = new Map((load.data ?? []).map((l) => [l.id, l]));
  return (
    <RoleGate allow={staff}>
      <PageTitle kicker="Workforce" title="Engineers & skills"
        description="Assignment is explainable: hard filters (skill, valid certification, availability, capacity), then a weighted score. A lapsed certification makes someone ineligible, whatever their skill level." />
      {engineers.error ? <ErrorState error={engineers.error} onRetry={() => engineers.refetch()} /> : engineers.isLoading ? <Skeleton className="h-64" /> : (
        <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {(engineers.data ?? []).map((e) => <EngineerCard key={e.id} e={e} util={byId.get(e.id)?.utilization ?? 0} />)}
        </div>
      )}
    </RoleGate>
  );
}

function EngineerCard({ e, util }: { e: Engineer; util: number }) {
  const { me } = useMe();
  const toast = useToast();
  const canSet = me?.role === "it_manager" || me?.id === e.id;
  const avail = useNxMutation((a: Engineer["availability"]) => nexusApi.setAvailability(e.id, a));
  return (
    <Panel title={<span className="flex items-center gap-2">{e.name}{e.is_simulated && <SimTag />}</span>} description={`${e.title ?? ""} · ${label(e.team)}`}
      actions={canSet ? (
        <Select aria-label={`Availability of ${e.name}`} className="w-32" value={e.availability} disabled={avail.isPending}
          onChange={(ev) => avail.mutate(ev.target.value as Engineer["availability"], { onError: (x) => toast({ tone: "danger", title: "Not changed", body: x instanceof ApiError ? x.message : String(x) }) })}
          options={[{ value: "available", label: "Available" }, { value: "busy", label: "Busy" }, { value: "offline", label: "Offline" }]} />
      ) : <Badge tone={e.availability === "available" ? "ok" : e.availability === "busy" ? "warn" : "neutral"}>{e.availability}</Badge>}>
      <div className="mb-3 grid grid-cols-3 gap-2 text-center text-xs">
        <div><div className="text-lg font-semibold tabular-nums">{e.active_assignments}/{e.max_concurrent}</div><div className="text-muted">workload</div></div>
        <div><div className="text-lg font-semibold tabular-nums">{e.resolved}</div><div className="text-muted">resolved</div></div>
        <div><div className="text-lg font-semibold tabular-nums">{Math.round(e.history_score)}</div><div className="text-muted">history score</div></div>
      </div>
      <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-surface-2" aria-hidden><div className="h-full bg-accent" style={{ width: `${Math.min(100, util * 100)}%` }} /></div>
      <ul className="space-y-1.5">
        {e.skills.map((s) => (
          <li key={s.skill} className="flex items-center justify-between gap-2 text-sm">
            <span className="flex items-center gap-1.5">{label(s.skill)}
              {s.requires_certification && (s.certified
                ? <span title={`certified until ${s.certified_until}`}><BadgeCheck aria-label="certified" className="h-3.5 w-3.5 text-ok" /></span>
                : <span title={s.certified_until ? `certification lapsed ${s.certified_until}` : "certification required"}><BadgeX aria-label="certification lapsed" className="h-3.5 w-3.5 text-danger" /></span>)}
            </span>
            <span className="flex gap-0.5" aria-label={`proficiency ${s.proficiency} of 5`}>
              {[1, 2, 3, 4, 5].map((n) => <span key={n} className={`h-1.5 w-4 rounded-full ${n <= s.proficiency ? "bg-accent" : "bg-surface-2"}`} />)}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
