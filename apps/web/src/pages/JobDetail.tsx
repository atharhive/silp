import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, Send } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Button, EnvelopeView, ErrorState, Icon, Input, MoneyCell, PageHeader, Section, SkeletonRows, StatusPill } from "@/design";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { humanize, shortId } from "@/lib/format";
import type { EventFilter } from "@/lib/jobs";
import { useProjectNames } from "@/lib/queries";
import type { Envelope, Job, SilpEvent } from "@/lib/types";
import { JobGraph } from "@/components/JobGraph";
import { TaskPanel } from "@/components/TaskPanel";
import { ThinkingPanel } from "@/components/ThinkingPanel";
import { Timeline } from "@/components/Timeline";

export function JobDetail() {
  const { id = "" } = useParams();
  const me = useMe();
  const projectName = useProjectNames();
  const queries = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState<EventFilter>({ type: "", actor: "" });

  const job = useQuery({ queryKey: ["job", id], queryFn: () => api.get<Job>(`/jobs/${id}`) });
  const events = useQuery({ queryKey: ["events", id], queryFn: () => api.get<SilpEvent[]>(`/jobs/${id}/events?limit=1000`) });

  const control = useMutation({
    mutationFn: (action: "pause" | "resume" | "confirm-plan") =>
      api.post<Job>(`/jobs/${id}/${action}`, action === "confirm-plan" ? {} : undefined),
    onSuccess: () => void queries.invalidateQueries({ queryKey: ["job", id] }),
  });

  if (job.isLoading) return <SkeletonRows rows={8} />;
  if (job.error || !job.data) return <ErrorState error={job.error} onRetry={() => void job.refetch()} />;
  const j = job.data;
  const task = j.tasks.find((t) => t.id === selected) ?? null;
  const canControl = me.role === "admin" || me.role === "project_manager";
  const hasBids = j.tasks.some((t) => t.skill === "bid_leveler" && t.status === "done");
  const pending = j.approvals.filter((a) => a.status === "pending").length;

  return (
    <>
      <PageHeader
        title={j.text}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StatusPill status={j.status} />
            <span className="num text-fg-3">{shortId(j.id)}</span>
            <span>{projectName(j.project_id)}</span>
            <span className="text-fg-3">via {j.channel}</span>
          </span>
        }
        actions={
          <>
            {hasBids && (
              <Button asChild>
                <Link to={`/jobs/${j.id}/bids`}>Compare bids</Link>
              </Button>
            )}
            {pending > 0 && (
              <Button asChild>
                <Link to="/approvals">{pending} to approve</Link>
              </Button>
            )}
            {canControl && j.status === "plan_review" && (
              <Button variant="primary" loading={control.isPending} onClick={() => control.mutate("confirm-plan")}>
                Confirm plan
              </Button>
            )}
            {canControl && j.status === "running" && (
              <Button loading={control.isPending} onClick={() => control.mutate("pause")}>
                <Icon as={Pause} /> Pause
              </Button>
            )}
            {canControl && j.status === "paused" && (
              <Button variant="primary" loading={control.isPending} onClick={() => control.mutate("resume")}>
                <Icon as={Play} /> Resume
              </Button>
            )}
          </>
        }
      />
      {control.error && (
        <p role="alert" className="mb-4 text-sm text-danger">
          {control.error.message}
        </p>
      )}

      <div className="space-y-6">
        <Section title="Now">
          <ThinkingPanel job={j} events={events.data ?? []} />
        </Section>

        <Section title={`Plan (${j.tasks.length} steps)`}>
          <div className={task ? "grid lg:grid-cols-[minmax(0,1fr)_26rem]" : ""}>
            <div className="min-w-0">
              {j.tasks.length === 0 ? (
                <p className="px-4 py-6 text-sm text-fg-2">There is no plan yet.</p>
              ) : (
                <JobGraph tasks={j.tasks} selectedId={selected} onSelect={setSelected} />
              )}
            </div>
            {task && (
              <div className="border-t border-line lg:border-t-0 lg:border-l">
                <TaskPanel task={task} onClose={() => setSelected(null)} />
              </div>
            )}
          </div>
        </Section>

        {j.approvals.length > 0 && (
          <Section title="Approvals" action={<Link to="/approvals" className="text-sm text-accent-text underline">Open inbox</Link>}>
            <ul>
              {j.approvals.map((a) => (
                <li key={a.id} className="flex items-center gap-3 border-b border-line px-3 py-2 last:border-b-0">
                  <span className="num w-5 text-xs text-fg-3">{a.step_index + 1}</span>
                  <span className="flex-1 text-sm text-fg">{humanize(a.action)}</span>
                  <Badge>{humanize(a.required_role)}</Badge>
                  <span className="w-28">
                    <MoneyCell value={a.amount_inr} />
                  </span>
                  <span className="w-24">
                    <StatusPill status={a.status} />
                  </span>
                </li>
              ))}
            </ul>
          </Section>
        )}

        <Ask jobId={j.id} />

        <Section title="Timeline">
          {events.isLoading ? <SkeletonRows rows={4} /> : <Timeline events={events.data ?? []} filter={filter} onFilter={setFilter} />}
        </Section>
      </div>
    </>
  );
}

function Ask({ jobId }: { jobId: string }) {
  const [question, setQuestion] = useState("");
  const ask = useMutation({ mutationFn: (q: string) => api.post<Envelope>(`/jobs/${jobId}/ask`, { question: q }) });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (question.trim()) ask.mutate(question.trim());
  };
  const answer = ask.data && typeof ask.data.data["answer"] === "string" ? ask.data.data["answer"] : null;
  return (
    <Section title="Ask about this job">
      <div className="space-y-3 p-4">
        <form onSubmit={submit} className="flex gap-2">
          <Input
            aria-label="Your question"
            placeholder="Where is the cement order?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={2000}
          />
          <Button type="submit" loading={ask.isPending} disabled={!question.trim()}>
            <Icon as={Send} /> Ask
          </Button>
        </form>
        {ask.error && (
          <p role="alert" className="text-sm text-danger">
            {ask.error.message}
          </p>
        )}
        {ask.data && (
          <div className="space-y-3 border-t border-line pt-3">
            {answer && <p className="text-sm text-fg">{answer}</p>}
            <EnvelopeView envelope={ask.data} showData={false} />
          </div>
        )}
      </div>
    </Section>
  );
}
