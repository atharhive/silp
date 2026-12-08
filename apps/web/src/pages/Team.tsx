import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Link2, Plus } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Button, DataTable, Dialog, EmptyState, ErrorState, Field, Icon, Input, PageHeader, Section, Select, SkeletonRows, type Column } from "@/design";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { humanize, inr } from "@/lib/format";
import { validatePolicy } from "@/lib/policy";
import type { Policy, Role, User } from "@/lib/types";

const ROLES: Role[] = ["admin", "project_manager", "site_engineer", "finance", "viewer", "service"];

export function Team() {
  const me = useMe();
  if (me.role !== "admin") {
    return (
      <>
        <PageHeader title="Team and roles" />
        <EmptyState title="Only an admin can see this page">
          Ask an admin to add people, change who can approve what, or link a Telegram account.
        </EmptyState>
      </>
    );
  }
  return <TeamAdmin />;
}

function TeamAdmin() {
  const [adding, setAdding] = useState(false);
  const [linking, setLinking] = useState<User | null>(null);
  const users = useQuery({ queryKey: ["admin", "users"], queryFn: () => api.get<User[]>("/admin/users") });

  const columns: Column<User>[] = [
    { key: "name", header: "Name", render: (u) => <span className="text-fg">{u.name}</span>, sortValue: (u) => u.name.toLowerCase() },
    { key: "email", header: "Email", render: (u) => <span className="text-fg-2">{u.email ?? "—"}</span>, sortValue: (u) => u.email ?? "" },
    { key: "role", header: "Role", render: (u) => <RoleEditor user={u} />, sortValue: (u) => u.role },
    { key: "keys", header: "API keys", align: "right", render: (u) => u.active_keys, sortValue: (u) => u.active_keys, mono: true },
    {
      key: "telegram",
      header: "Telegram",
      render: (u) =>
        u.telegram_linked ? (
          <span className="text-success">Linked</span>
        ) : (
          <Button size="sm" onClick={() => setLinking(u)} aria-label={`Link Telegram for ${u.name}`}>
            <Icon as={Link2} /> Link
          </Button>
        ),
    },
    { key: "active", header: "Status", render: (u) => (u.is_active ? "Active" : <span className="text-fg-3">Inactive</span>) },
  ];

  return (
    <>
      <PageHeader
        title="Team and roles"
        subtitle="Who can do what. Assign roles, choose who can approve what, and set approval limits."
        actions={
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Icon as={Plus} /> Add person
          </Button>
        }
      />
      <div className="space-y-6">
        <Section title="People">
          {users.error ? (
            <ErrorState error={users.error} onRetry={() => void users.refetch()} />
          ) : (
            <DataTable label="People" columns={columns} rows={users.data} loading={users.isLoading} rowKey={(u) => u.id} empty={<EmptyState title="No people yet">Add the first person.</EmptyState>} />
          )}
        </Section>
        <PolicyEditor />
      </div>
      <AddPerson open={adding} onOpenChange={setAdding} />
      {linking && <LinkCode user={linking} onClose={() => setLinking(null)} />}
    </>
  );
}

function RoleEditor({ user }: { user: User }) {
  const queries = useQueryClient();
  const change = useMutation({
    mutationFn: (role: Role) => api.post<{ user_id: string; role: Role }>(`/admin/users/${user.id}/role`, { role }),
    onSuccess: () => void queries.invalidateQueries({ queryKey: ["admin", "users"] }),
  });

  return (
    <div className="space-y-1">
      <Select
        aria-label={`Role for ${user.name}`}
        value={user.role}
        disabled={change.isPending}
        onChange={(e) => change.mutate(e.target.value as Role)}
      >
        {ROLES.map((r) => (
          <option key={r} value={r}>
            {humanize(r)}
          </option>
        ))}
      </Select>
      {change.error && (
        <p role="alert" className="text-xs text-danger">
          {change.error.message}
        </p>
      )}
    </div>
  );
}

function Secret({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-1">
      <p className="text-sm text-fg">{label}</p>
      <div className="flex items-center gap-2">
        <code className="num flex-1 rounded-md bg-surface-2 px-3 py-2 text-sm break-all text-fg">{value}</code>
        <Button
          aria-label={`Copy ${label.toLowerCase()}`}
          onClick={() => {
            void navigator.clipboard?.writeText(value);
            setCopied(true);
          }}
        >
          <Icon as={Copy} /> {copied ? "Copied" : "Copy"}
        </Button>
      </div>
    </div>
  );
}

function AddPerson({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const queries = useQueryClient();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("site_engineer");
  const [issueKey, setIssueKey] = useState(true);
  const create = useMutation({
    mutationFn: () => api.post<{ user_id: string; role: string; api_key: string | null }>("/admin/users", { name: name.trim(), role, email: email.trim() || undefined, issue_key: issueKey }),
    onSuccess: () => void queries.invalidateQueries({ queryKey: ["admin", "users"] }),
  });
  const close = (o: boolean) => {
    if (!o) {
      create.reset();
      setName("");
      setEmail("");
    }
    onOpenChange(o);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim()) create.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={close} title="Add person" description="They sign in with an API key, or link Telegram with a one-time code.">
      {create.data ? (
        <div className="space-y-4">
          <p className="text-sm text-fg">
            {name} was added as {humanize(create.data.role)}.
          </p>
          {create.data.api_key ? (
            <>
              <Secret label="API key" value={create.data.api_key} />
              <p className="flex items-start gap-2 text-sm text-warning">
                <Icon as={KeyRound} className="mt-0.5" /> This key is shown once. Copy it now and send it to them privately.
              </p>
            </>
          ) : (
            <p className="text-sm text-fg-2">No key was issued. Link their Telegram from the list.</p>
          )}
          <div className="flex justify-end">
            <Button variant="primary" onClick={() => close(false)}>
              Done
            </Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <Field label="Name">{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} required />}</Field>
          <Field label="Email (optional)">{(p) => <Input {...p} type="email" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <Field label="Role" error={create.error?.message}>
            {(p) => (
              <Select {...p} value={role} onChange={(e) => setRole(e.target.value as Role)}>
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {humanize(r)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <label className="flex items-center gap-2 text-sm text-fg">
            <input type="checkbox" checked={issueKey} onChange={(e) => setIssueKey(e.target.checked)} /> Issue an API key now
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={create.isPending} disabled={!name.trim()}>
              Add
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function LinkCode({ user, onClose }: { user: User; onClose: () => void }) {
  const make = useMutation({ mutationFn: () => api.post<{ code: string; expires_at: string }>("/admin/telegram/link-code", { user_id: user.id }) });
  useEffect(() => {
    make.mutate();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one code per opening of the dialog
  }, []);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Link Telegram for ${user.name}`} description="Ask them to send this code to the Silp bot. It works once and expires soon.">
      {make.isPending && <SkeletonRows rows={1} />}
      {make.error && <ErrorState error={make.error} />}
      {make.data && <Secret label="Link code" value={make.data.code} />}
      <div className="mt-4 flex justify-end">
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      </div>
    </Dialog>
  );
}

function PolicyEditor() {
  const policy = useQuery({ queryKey: ["admin", "policy"], queryFn: () => api.get<Policy>("/admin/policies") });
  if (policy.isLoading) return <Section title="Approval limits"><SkeletonRows rows={3} /></Section>;
  if (policy.error || !policy.data) return <ErrorState error={policy.error} onRetry={() => void policy.refetch()} />;
  return <PolicyForm p={policy.data} />;
}

const draftOf = (p: Policy) => ({ project_manager: String(p.limits_inr.project_manager), finance: String(p.limits_inr.finance), hours: String(p.escalation_hours) });

function PolicyForm({ p }: { p: Policy }) {
  const queries = useQueryClient();
  const [draft, setDraft] = useState(() => draftOf(p));
  const save = useMutation({
    mutationFn: (v: { pm: number; fin: number; hours: number }) =>
      api.put<Policy>("/admin/policies", { project_manager_limit_inr: v.pm, finance_limit_inr: v.fin, escalation_hours: v.hours, first_time_vendor_role: p.first_time_vendor_role }),
    onSuccess: (saved) => {
      queries.setQueryData(["admin", "policy"], saved);
      setDraft(draftOf(saved));
    },
  });
  const { errors, value } = validatePolicy(draft);
  const dirty = draft.project_manager !== String(p.limits_inr.project_manager) || draft.finance !== String(p.limits_inr.finance) || draft.hours !== String(p.escalation_hours);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (value) save.mutate(value);
  };
  return (
    <Section title="Approval limits">
      <form onSubmit={submit} className="space-y-4 p-4">
        <p className="max-w-2xl text-sm text-fg-2">
          A purchase order up to the first limit needs a project manager. Up to the second it needs finance as well. Above that, an admin decides. Changes apply to the next approval, within seconds, with no restart.
        </p>
        {p.load_error && <p role="alert" className="text-sm text-warning">The saved policy file could not be read, so the last good one is in use: {p.load_error}</p>}
        <div className="grid max-w-3xl gap-4 md:grid-cols-3">
          <Field label="Project manager limit (₹)" error={errors.project_manager} hint={value ? inr(value.pm) : undefined}>
            {(f) => <Input {...f} inputMode="numeric" className="num" value={draft.project_manager} onChange={(e) => setDraft({ ...draft, project_manager: e.target.value })} />}
          </Field>
          <Field label="Finance limit (₹)" error={errors.finance} hint={value ? inr(value.fin) : undefined}>
            {(f) => <Input {...f} inputMode="numeric" className="num" value={draft.finance} onChange={(e) => setDraft({ ...draft, finance: e.target.value })} />}
          </Field>
          <Field label="Escalate after (hours)" error={errors.hours}>
            {(f) => <Input {...f} inputMode="numeric" className="num" value={draft.hours} onChange={(e) => setDraft({ ...draft, hours: e.target.value })} />}
          </Field>
        </div>
        {p.always_human.length > 0 && (
          <p className="text-sm text-fg-2">
            Always needs a person, whatever the amount: {p.always_human.map(humanize).join(", ")}. This list cannot be edited here.
          </p>
        )}
        {save.error && <p role="alert" className="text-sm text-danger">{save.error.message}</p>}
        {save.isSuccess && !dirty && <p role="status" className="text-sm text-success">Saved. The limits now in force are {inr(p.limits_inr.project_manager)} and {inr(p.limits_inr.finance)}.</p>}
        <Button type="submit" variant="primary" loading={save.isPending} disabled={!dirty || !value}>
          Save limits
        </Button>
      </form>
    </Section>
  );
}

