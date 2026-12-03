import { useState, type FormEvent } from "react";
import { ApiError, Button, Dialog, Field, Input, Select, Textarea, useToast } from "../../shared";
import { useCreateTicket } from "../../hooks/queries";
import type { Ticket, TicketCreate } from "../../types/api";

const EMPTY: TicketCreate = { subject: "", body: "", customer_email: "", channel: "web" };

export function NewTicketDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (t: Ticket) => void }) {
  const [form, setForm] = useState<TicketCreate>(EMPTY);
  const create = useCreateTicket();
  const toast = useToast();
  const fieldErrors: Record<string, string> = {};
  if (create.error instanceof ApiError && create.error.isValidation && Array.isArray(create.error.details)) {
    for (const d of create.error.details as { loc: string[]; msg: string }[]) fieldErrors[d.loc[d.loc.length - 1]] = d.msg;
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const t = await create.mutateAsync(form);
      toast({ tone: "ok", title: `Ticket #${t.id} created` });
      setForm(EMPTY);
      create.reset();
      onCreated(t);
    } catch (err) {
      if (!(err instanceof ApiError && err.isValidation)) toast({ tone: "danger", title: "Couldn't create the ticket", body: (err as Error).message });
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title="New support ticket" description="Submit a ticket as a customer would. You can run the agent on it next."
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" type="submit" form="new-ticket" loading={create.isPending}>Create ticket</Button>
      </>}>
      <form id="new-ticket" onSubmit={submit} className="space-y-4" noValidate>
        <Field label="Subject" htmlFor="t-subject" error={fieldErrors.subject}>
          <Input id="t-subject" required minLength={3} maxLength={200} value={form.subject} invalid={!!fieldErrors.subject}
            onChange={(e) => setForm({ ...form, subject: e.target.value })} placeholder="e.g. Password reset email never arrives" />
        </Field>
        <Field label="Description" htmlFor="t-body" error={fieldErrors.body} hint={`${form.body.length}/8000`}>
          <Textarea id="t-body" required minLength={10} maxLength={8000} rows={6} value={form.body} invalid={!!fieldErrors.body}
            onChange={(e) => setForm({ ...form, body: e.target.value })} placeholder="What happened? What did you expect?" />
        </Field>
        <div className="grid gap-4 sm:grid-cols-[1fr_10rem]">
          <Field label="Customer email" htmlFor="t-email" error={fieldErrors.customer_email}>
            <Input id="t-email" type="email" required value={form.customer_email} invalid={!!fieldErrors.customer_email}
              onChange={(e) => setForm({ ...form, customer_email: e.target.value })} placeholder="customer@company.com" />
          </Field>
          <Field label="Channel" htmlFor="t-channel">
            <Select id="t-channel" value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value as TicketCreate["channel"] })}
              options={["web", "email", "chat", "phone"].map((v) => ({ value: v, label: v }))} />
          </Field>
        </div>
      </form>
    </Dialog>
  );
}
