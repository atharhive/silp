import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Badge, Button, DataTable, Dialog, EmptyState, ErrorState, Field, Icon, PageHeader, Section, StatusPill, Textarea, type Column } from "@/design";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { ago, humanize } from "@/lib/format";
import type { Invention } from "@/lib/types";

export function Inventions() {
  const me = useMe();
  const [open, setOpen] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const list = useQuery({ queryKey: ["inventions"], queryFn: () => api.get<Invention[]>("/inventions") });
  const canAsk = me.role === "admin" || me.role === "project_manager";

  const columns: Column<Invention>[] = [
    {
      key: "name",
      header: "Skill",
      render: (i) => (
        <span className="flex flex-col py-1">
          <span className="num text-fg">{i.name} <span className="text-fg-3">v{i.version}</span></span>
          <span className="max-w-[28rem] truncate text-xs text-fg-3">{i.description}</span>
        </span>
      ),
      sortValue: (i) => i.name,
    },
    { key: "status", header: "Status", render: (i) => <StatusPill status={i.status} />, sortValue: (i) => i.status },
    {
      key: "tests",
      header: "Tests",
      align: "right",
      render: (i) => (i.tests?.output ? `${i.tests.output.passed} / ${i.tests.output.total}` : "—"),
    },
    { key: "sandbox", header: "Sandbox", render: (i) => (i.sandbox_level ? <Badge>{i.sandbox_level === "container" ? "Container" : "Reduced"}</Badge> : "—") },
    { key: "uses", header: "Used", align: "right", render: (i) => i.uses, sortValue: (i) => i.uses },
    { key: "age", header: "Written", align: "right", render: (i) => <span className="text-fg-2">{ago(i.created_at)}</span>, sortValue: (i) => i.created_at },
  ];

  return (
    <>
      <PageHeader
        title="Inventions"
        subtitle="Skills Silp wrote for itself. Each is scanned, tested in a sandbox and approved by an admin before it can be used."
        actions={canAsk ? <Button variant="primary" onClick={() => setAsking(true)}><Icon as={Plus} /> Ask for a new skill</Button> : undefined}
      />
      <Section title="Skills">
        {list.error ? (
          <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        ) : (
          <DataTable
            label="Inventions"
            columns={columns}
            rows={list.data}
            loading={list.isLoading}
            rowKey={(i) => i.id}
            onRowClick={(i) => setOpen(i.id)}
            empty={<EmptyState title="Nothing invented yet">When a job needs a capability no skill has, ask Silp to write one. It will appear here for review.</EmptyState>}
          />
        )}
      </Section>
      {open && <Review id={open} onClose={() => setOpen(null)} />}
      <Ask open={asking} onOpenChange={setAsking} onDone={(id) => setOpen(id)} />
    </>
  );
}

function Ask({ open, onOpenChange, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; onDone: (id: string) => void }) {
  const queries = useQueryClient();
  const [text, setText] = useState("");
  const make = useMutation({
    mutationFn: () => api.post<Invention>("/inventions", { description: text.trim() }),
    onSuccess: (inv) => {
      void queries.invalidateQueries({ queryKey: ["inventions"] });
      setText("");
      onOpenChange(false);
      onDone(inv.id);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim().length >= 5) make.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Ask for a new skill" description="Describe the work in plain words. Silp writes the skill and tests it; you review it before anyone can use it.">
      <form onSubmit={submit} className="space-y-4">
        <Field label="What should the skill do?" error={make.error?.message}>
          {(p) => <Textarea {...p} value={text} onChange={(e) => setText(e.target.value)} placeholder="Convert a rebar schedule into bar bending weights" required maxLength={2000} />}
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" variant="primary" loading={make.isPending} disabled={text.trim().length < 5}>Write it</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Review({ id, onClose }: { id: string; onClose: () => void }) {
  const me = useMe();
  const queries = useQueryClient();
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const inv = useQuery({ queryKey: ["inventions", id], queryFn: () => api.get<Invention>(`/inventions/${id}`) });
  const decide = useMutation({
    mutationFn: (v: { approve: boolean; reason?: string }) => api.post<Invention>(`/inventions/${id}/decide`, v),
    onSuccess: (saved) => {
      queries.setQueryData(["inventions", id], saved);
      void queries.invalidateQueries({ queryKey: ["inventions"] });
      setRejecting(false);
    },
  });
  const i = inv.data;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={i ? `${i.name} v${i.version}` : "Invention"} description={i?.description}>
      {inv.isLoading && <p className="text-sm text-fg-2">Loading…</p>}
      {inv.error && <ErrorState error={inv.error} />}
      {i && (
        <div className="max-h-[70vh] space-y-4 overflow-y-auto pr-1">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <StatusPill status={i.status} />
            {i.sandbox_level && <Badge>{i.sandbox_level === "container" ? "Container sandbox" : "Reduced sandbox"}</Badge>}
            <span className="text-fg-3">Used {i.uses} times</span>
          </div>
          {i.sandbox_level === "reduced" && (
            <p className="rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">Docker was not available, so this ran in a reduced sandbox with no network isolation. Review the code with that in mind.</p>
          )}
          <section aria-label="Safety scan">
            <h4 className="mb-1 text-xs text-fg-3">Safety scan</h4>
            {i.scan.length === 0 ? (
              <p className="text-sm text-success">No findings.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {i.scan.map((f, n) => (
                  <li key={n} className={f.severity === "error" ? "text-danger" : "text-fg-2"}>{humanize(f.rule)}: {f.message}</li>
                ))}
              </ul>
            )}
          </section>
          <section aria-label="Test results">
            <h4 className="mb-1 text-xs text-fg-3">Tests in the sandbox</h4>
            {i.tests ? (
              <p className={i.tests.ok ? "text-sm text-success" : "text-sm text-danger"}>
                {i.tests.timed_out ? "Timed out." : i.tests.output ? `${i.tests.output.passed} of ${i.tests.output.total} passed` : i.tests.detail}
                {i.tests.output?.failed.map((f) => <span key={f.test} className="num block text-xs">{f.test}</span>)}
              </p>
            ) : (
              <p className="text-sm text-fg-2">Not run: the safety scan stopped it first.</p>
            )}
          </section>
          {i.risk_notes.length > 0 && (
            <section aria-label="Risk notes">
              <h4 className="mb-1 text-xs text-fg-3">Risk notes from the author</h4>
              <ul className="list-disc space-y-1 pl-5 text-sm text-fg">{i.risk_notes.map((r) => <li key={r}>{r}</li>)}</ul>
            </section>
          )}
          {i.files && Object.entries(i.files).map(([name, text]) => (
            <details key={name}>
              <summary className="num cursor-pointer text-sm text-fg">{name}</summary>
              <pre className="num scroll-quiet mt-1 max-h-72 overflow-auto rounded-md bg-surface-2 p-3 text-xs leading-5 whitespace-pre-wrap text-fg">{text}</pre>
            </details>
          ))}
          {i.decided_at && <p className="text-sm text-fg-2">{i.status === "active" ? "Approved" : "Rejected"} {ago(i.decided_at)}{i.decision_reason ? `: ${i.decision_reason}` : ""}</p>}
          {decide.error && <p role="alert" className="text-sm text-danger">{decide.error.message}</p>}
          {i.status === "pending_approval" && me.role === "admin" && (
            rejecting ? (
              <div className="space-y-2">
                <Field label="Reason for rejecting">{(p) => <Textarea {...p} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
                <div className="flex gap-2">
                  <Button variant="danger" disabled={!reason.trim()} loading={decide.isPending} onClick={() => decide.mutate({ approve: false, reason })}>Reject</Button>
                  <Button variant="ghost" onClick={() => setRejecting(false)}>Cancel</Button>
                </div>
              </div>
            ) : (
              <div className="flex gap-2">
                <Button variant="primary" loading={decide.isPending} onClick={() => decide.mutate({ approve: true })}>Approve and activate</Button>
                <Button onClick={() => setRejecting(true)}>Reject</Button>
              </div>
            )
          )}
          {i.status === "pending_approval" && me.role !== "admin" && <p className="text-sm text-fg-2">An admin has to approve this before it can be used.</p>}
        </div>
      )}
    </Dialog>
  );
}
