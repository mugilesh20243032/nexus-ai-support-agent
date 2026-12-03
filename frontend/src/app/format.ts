import type { Tone } from "../shared";

export const label = (s: string | null | undefined) => (s ? s.replaceAll("_", " ") : "—");

export const URGENCY_TONE: Record<string, Tone> = { critical: "danger", high: "warn", medium: "info", low: "neutral" };
export const URGENCY_RANK: Record<string, number> = { critical: 4, high: 3, medium: 2, low: 1 };

export const ACTION_LABEL: Record<string, string> = {
  send_customer_reply: "Send reply to customer",
  close_ticket: "Close ticket",
  escalate_ticket: "Escalate",
  none: "No action",
};

export function timeAgo(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export const pct = (x: number) => `${Math.round(x * 100)}%`;
