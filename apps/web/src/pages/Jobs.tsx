import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Button, DataTable, Dialog, EmptyState, ErrorState, Field, Icon, Input, PageHeader, Section, Select, StatusPill, Textarea, type Column } from "@/design";
import { api } from "@/lib/api";
import { ago, shortId } from "@/lib/format";
import { useProject } from "@/lib/project";
import { useProjectNames } from "@/lib/queries";
import type { JobSummary } from "@/lib/types";

export function Jobs() {
  const { current, projects } = useProject();
  const navigate = useNavigate();
  const projectName = useProjectNames();
  const [open, setOpen] = useState(false);
  const jobs = useQuery({
    queryKey: ["jobs", current?.id ?? "all"],
    queryFn: () => api.get<JobSummary[]>(`/jobs?limit=100${current ? `&project_id=${current.id}` : ""}`),
  });

  const columns: Column<JobSummary>[] = [
    {
      key: "text",
      header: "Request",
      render: (j) => (
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="max-w-[22rem] truncate text-fg">{j.text}</span>
          <span className="num text-xs text-fg-3">{shortId(j.id)}</span>
        </span>
      ),
      sortValue: (j) => j.text,
    },
    ...(current ? [] : [{ key: "project", header: "Project", render: (j: JobSummary) => projectName(j.project_id), sortValue: (j: JobSummary) => projectName(j.project_id) }]),
    { key: "status", header: "Status", render: (j) => <StatusPill status={j.status} />, sortValue: (j) => j.status },
    { key: "progress", header: "Steps done", align: "right", render: (j) => (j.tasks_total ? `${j.tasks_done} / ${j.tasks_total}` : "—") },
    { key: "channel", header: "Channel", render: (j) => j.channel, sortValue: (j) => j.channel },
    { key: "created", header: "Started", align: "right", render: (j) => <span className="text-fg-2">{ago(j.created_at)}</span>, sortValue: (j) => j.created_at },
  ];

  return (
    <>
      <PageHeader
        title="Jobs"
        subtitle={current ? current.name : "All projects"}
        actions={
          <>
            <NewProject />
            <Button variant="primary" onClick={() => setOpen(true)} disabled={projects.length === 0}>
              <Icon as={Plus} /> New request
            </Button>
          </>
        }
      />
      <Section title="Jobs">
        {jobs.error ? (
          <ErrorState error={jobs.error} onRetry={() => void jobs.refetch()} />
        ) : (
          <DataTable
            label="Jobs"
            columns={columns}
            rows={jobs.data}
            loading={jobs.isLoading}
            rowKey={(j) => j.id}
            onRowClick={(j) => navigate(`/jobs/${j.id}`)}
            empty={<EmptyState title="No jobs yet">Describe what the site needs and Silp will plan it.</EmptyState>}
          />
        )}
      </Section>
      <NewRequest open={open} onOpenChange={setOpen} />
    </>
  );
}

function NewProject() {
  const queries = useQueryClient();
  const { select } = useProject();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [location, setLocation] = useState("");
  const create = useMutation({
    mutationFn: () => api.post<{ id: string }>("/projects", { name: name.trim(), location: location.trim() }),
    onSuccess: (project) => {
      void queries.invalidateQueries({ queryKey: ["projects"] });
      select(project.id);
      setName("");
      setLocation("");
      setOpen(false);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim() && location.trim()) create.mutate();
  };

  return (
    <>
      <Button onClick={() => setOpen(true)}>
        <Icon as={Plus} /> New project
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="New project"
        description="Create a construction project. You can upload BOQs and start requests afterwards."
      >
        <form onSubmit={submit} className="space-y-4">
          <Field label="Project name" error={create.error?.message}>
            {(props) => (
              <Input {...props} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />
            )}
          </Field>
          <Field label="Location">
            {(props) => (
              <Input {...props} value={location} onChange={(e) => setLocation(e.target.value)} required maxLength={200} />
            )}
          </Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={create.isPending} disabled={!name.trim() || !location.trim()}>
              Create project
            </Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}

function NewRequest({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { projects, current } = useProject();
  const navigate = useNavigate();
  const queries = useQueryClient();
  const [projectId, setProjectId] = useState("");
  const [text, setText] = useState("");
  const chosen = projectId || current?.id || projects[0]?.id || "";
  const start = useMutation({
    mutationFn: () => api.post<{ id: string }>("/jobs", { project_id: chosen, text: text.trim() }),
    onSuccess: (job) => {
      void queries.invalidateQueries({ queryKey: ["jobs"] });
      setText("");
      onOpenChange(false);
      navigate(`/jobs/${job.id}`);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim() && chosen) start.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="New request" description="Say what is needed in plain words. Silp plans it and asks the right person before anything is sent or ordered.">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Project">
          {(props) => (
            <Select {...props} value={chosen} onChange={(e) => setProjectId(e.target.value)}>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="What is needed" error={start.error?.message}>
          {(props) => (
            <Textarea {...props} value={text} onChange={(e) => setText(e.target.value)} placeholder="40 MT TMT bars at Baner by 20 Jan" required maxLength={4000} />
          )}
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={start.isPending} disabled={!text.trim()}>
            Start
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
