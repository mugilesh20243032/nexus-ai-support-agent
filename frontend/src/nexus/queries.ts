import { useMutation, useQuery, useQueryClient, type QueryKey, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { nexusApi } from "../services/nexus";
import type { Identity, NexusEvent } from "../types/nexus";
import { getIdentity, setIdentity, useIdentityId } from "./identity";

/** Every NEXUS query key starts with ["nx", identity] so switching identity never shows another person's cached data. */
export function useNxKey(...parts: unknown[]): QueryKey {
  return ["nx", useIdentityId(), ...parts];
}

export function useIdentities() {
  return useQuery({ queryKey: ["nx-identities"], queryFn: nexusApi.identities, staleTime: 60_000 });
}

/** The acting identity. Picks the demo IT manager on first visit so every section has data to show. */
export function useMe(): { me: Identity | undefined; identities: Identity[]; loading: boolean; error: unknown } {
  const id = useIdentityId();
  const ids = useIdentities();
  const list = ids.data ?? [];
  useEffect(() => {
    if (!ids.data?.length) return;
    if (!id || !ids.data.some((i) => i.id === id)) {
      const pick = ids.data.find((i) => i.role === "it_manager") ?? ids.data[0];
      setIdentity(pick.id);
    }
  }, [id, ids.data]);
  return { me: list.find((i) => i.id === id), identities: list, loading: ids.isLoading, error: ids.error };
}

export function useIsStaff(): boolean {
  const { me } = useMe();
  return me?.role === "engineer" || me?.role === "it_manager";
}

const kinds = {
  overview: () => nexusApi.overview(),
  agents: () => nexusApi.agents(),
  analytics: () => nexusApi.analytics(),
  simulation: () => nexusApi.simulation(),
  engineerLoad: () => nexusApi.engineerLoad(),
  engineers: () => nexusApi.engineers(),
  devices: () => nexusApi.devices(),
  incidents: () => nexusApi.incidents(),
  plans: () => nexusApi.plans(),
  pendingPlans: () => nexusApi.plans({ status: "awaiting_approval" }),
  assignments: () => nexusApi.assignments(),
  tasks: () => nexusApi.tasks(),
  conversations: () => nexusApi.conversations(),
  recentEvents: () => nexusApi.recentEvents(60),
} as const;
type Kind = keyof typeof kinds;
type KindResult = { [K in Kind]: Awaited<ReturnType<(typeof kinds)[K]>> };

export function useNx<K extends Kind>(kind: K, opts: { enabled?: boolean; refetchInterval?: number } = {}): UseQueryResult<KindResult[K]> {
  const key = useNxKey(kind);
  const id = useIdentityId();
  return useQuery<KindResult[K]>({
    queryKey: key,
    queryFn: kinds[kind] as () => Promise<KindResult[K]>,
    enabled: !!id && (opts.enabled ?? true),
    refetchInterval: opts.refetchInterval,
  });
}

export function useNxOne<T>(name: string, id: string | undefined | null, fn: (id: string) => Promise<T>, opts: { refetchInterval?: number } = {}) {
  const key = useNxKey(name, id);
  const who = useIdentityId();
  return useQuery({ queryKey: key, queryFn: () => fn(id as string), enabled: !!id && !!who, refetchInterval: opts.refetchInterval });
}

/** Mutations refresh every NEXUS view: the backend changes several resources per action (plan, run, incident, chat). */
export function useNxMutation<A, R>(fn: (a: A) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSettled: () => qc.invalidateQueries({ queryKey: ["nx"] }) });
}

/**
 * Live NEXUS events over SSE (backed by the durable nexus_events table, resumable with Last-Event-ID, which the browser's
 * EventSource sends automatically on reconnect). Each event refreshes the cached views shortly after it arrives.
 */
export function useNexusStream(path: string | null, opts: { keep?: number; onEvent?: (e: NexusEvent) => void } = {}) {
  const qc = useQueryClient();
  const [events, setEvents] = useState<NexusEvent[]>([]);
  const [state, setState] = useState<"idle" | "connecting" | "live" | "reconnecting" | "unsupported">("idle");
  const onEvent = useRef(opts.onEvent);
  onEvent.current = opts.onEvent;
  const keep = opts.keep ?? 80;
  const identity = useIdentityId();

  useEffect(() => {
    setEvents([]);
    if (!path || !identity) { setState("idle"); return; }
    if (typeof EventSource === "undefined") { setState("unsupported"); return; }
    setState("connecting");
    const es = new EventSource(nexusApi.streamUrl(path));
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = () => {
      clearTimeout(timer);
      timer = setTimeout(() => qc.invalidateQueries({ queryKey: ["nx", getIdentity()] }), 250);
    };
    es.onopen = () => setState("live");
    es.onerror = () => setState(es.readyState === EventSource.CLOSED ? "idle" : "reconnecting");
    es.onmessage = (m) => {
      try {
        const e = JSON.parse(m.data) as NexusEvent;
        if (!e || typeof e.seq !== "number") return;
        setEvents((prev) => (prev.some((p) => p.seq === e.seq) ? prev : [...prev, e].slice(-keep)));
        onEvent.current?.(e);
        refresh();
      } catch { /* ignore keep-alives and malformed frames */ }
    };
    return () => { clearTimeout(timer); es.close(); };
  }, [path, identity, keep, qc]);

  return { events, state };
}
