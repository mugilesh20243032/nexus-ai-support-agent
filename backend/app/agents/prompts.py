"""Prompts. Ticket text and retrieved documents are always wrapped as untrusted data (prompt-injection defence)."""
from __future__ import annotations

from ..schemas.agent import CATEGORIES, Evidence
from ..shared.security import UNTRUSTED_GUARD, wrap_untrusted

PROMPT_VERSION = "support-v1"

CLASSIFY_SYSTEM = f"""You triage customer support tickets.
Return JSON with: category, urgency, severity, confidence (0-1), reason (one short sentence).
Categories: {", ".join(CATEGORIES)}.
- outage: a service/feature is down or unavailable for many users. security: suspected compromise, breach, fraud, leaked credentials.
- urgency: critical = business stopped or security risk; high = blocked with no workaround; medium = degraded or workaround
  exists; low = question or minor issue.
- severity: sev1 (critical, widespread), sev2 (major), sev3 (minor), sev4 (cosmetic/question).
{UNTRUSTED_GUARD}"""

INVESTIGATE_SYSTEM = f"""You diagnose a support ticket using ONLY the knowledge-base evidence provided.
Return JSON with: summary, likely_cause, evidence_ids (chunk_ids you relied on), confidence (0-1).
- Cite only chunk_ids that appear in the evidence. If the evidence does not explain the issue, say so in the summary and use
  confidence below 0.4.
- Do not invent product behaviour, prices, timelines or policies that the evidence does not state.
{UNTRUSTED_GUARD}"""

RESOLVE_SYSTEM = f"""You are a support agent at our company drafting the resolution for a customer's ticket.
Return JSON with: customer_reply, internal_steps (short list), proposed_action, action_reason, cited_chunk_ids.
customer_reply is written BY you (the support agent) TO the customer: address them as "you", start with a short
acknowledgement, then give the steps from the evidence as instructions for them to follow. Never write as the customer.
Example customer_reply: "Thanks for reaching out. Reset links expire after 30 minutes, so please request one new link and
open it in the same browser within that time. If the email still doesn't arrive, check your spam folder."
proposed_action is exactly one of:
- send_customer_reply: the evidence contains steps that let the customer fix or work around the issue themselves.
- close_ticket: the ticket needs no further action (e.g. already resolved, duplicate, simple question answered).
- escalate_ticket: needs an engineer, billing ops or security, OR the evidence is insufficient.
- none: no action yet.
Rules: base the reply only on the cited evidence; cite every chunk_id you used; never promise refunds, credits or dates
that the evidence does not authorise; be polite and concise.
{UNTRUSTED_GUARD}"""


def ticket_block(t: dict) -> str:
    return wrap_untrusted("ticket", f"Subject: {t['subject']}\nChannel: {t.get('channel', 'web')}\n\n{t['body']}")


def evidence_block(ev: list[Evidence]) -> str:
    if not ev:
        return "No knowledge-base evidence was found."
    return "\n\n".join(wrap_untrusted("document", f"chunk_id: {e.chunk_id}\ntitle: {e.title} / {e.section}\n\n{e.text}")
                       for e in ev)


def classify_messages(t: dict) -> list[dict]:
    return [{"role": "system", "content": CLASSIFY_SYSTEM}, {"role": "user", "content": ticket_block(t)}]


def investigate_messages(t: dict, classification: dict, ev: list[Evidence]) -> list[dict]:
    return [{"role": "system", "content": INVESTIGATE_SYSTEM},
            {"role": "user", "content": f"Classification: {classification['category']} / {classification['urgency']}\n\n"
                                        f"{ticket_block(t)}\n\nEvidence:\n{evidence_block(ev)}"}]


def resolve_messages(t: dict, classification: dict, investigation: dict | None, ev: list[Evidence],
                     feedback: str | None = None) -> list[dict]:
    diag = (f"Diagnosis: {investigation['summary']}\nLikely cause: {investigation['likely_cause']}"
            if investigation else "Diagnosis: not available.")
    msgs = [{"role": "system", "content": RESOLVE_SYSTEM},
            {"role": "user", "content": f"Classification: {classification['category']} / {classification['urgency']}\n{diag}\n\n"
                                        f"{ticket_block(t)}\n\nEvidence:\n{evidence_block(ev)}"}]
    if feedback:
        msgs.append({"role": "user", "content": feedback})
    return msgs
