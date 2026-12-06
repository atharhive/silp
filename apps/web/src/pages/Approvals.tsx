import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApprovalCard, EmptyState, ErrorState, PageHeader, SkeletonRows } from "@/design";
import { api } from "@/lib/api";
import { evidenceFor, isWaiting, stepCount } from "@/lib/approvals";
import { cn } from "@/lib/cn";
import { useProject } from "@/lib/project";
import type { Approval, Job } from "@/lib/types";

export function Approvals() {
  const { current } = useProject();
  const queries = useQueryClient();
  const [mine, setMine] = useState(true);
  const list = useQuery({
    queryKey: ["approvals", { mine }],
    queryFn: () => api.get<Approval[]>(`/approvals?mine=${mine}`),
  });
  const jobIds = [...new Set((list.data ?? []).map((a) => a.job_id))];
  const jobs = useQueries({
    queries: jobIds.map((id) => ({ queryKey: ["job", id], queryFn: () => api.get<Job>(`/jobs/${id}`) })),
  });
  const jobById = new Map(jobs.flatMap((q) => (q.data ? [[q.data.id, q.data] as const] : [])));

  const decide = useMutation({
    mutationFn: (v: { id: string; approve: boolean; reason: string }) =>
      api.post(`/approvals/${v.id}/decide`, { approve: v.approve, reason: v.reason || undefined }),
    onSettled: () => {
      void queries.invalidateQueries({ queryKey: ["approvals"] });
      void queries.invalidateQueries({ queryKey: ["job"] });
      void queries.invalidateQueries({ queryKey: ["overview"] });
    },
  });

  const rows = (list.data ?? []).filter((a) => {
    const job = jobById.get(a.job_id);
    return !current || !job || job.project_id === current.id;
  });

  return (
    <>
      <PageHeader
        title="Approvals"
        subtitle="Nothing is sent or ordered until a person approves it here, on Telegram or through the API."
        actions={
          <div role="group" aria-label="Show" className="inline-flex rounded-md border border-line-strong p-0.5">
            {(
              [
                [true, "Mine"],
                [false, "All pending"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={label}
                type="button"
                aria-pressed={mine === value}
                onClick={() => setMine(value)}
                className={cn(
                  "h-7 rounded-md px-3 text-sm",
                  mine === value ? "bg-surface-2 text-fg" : "text-fg-2 hover:text-fg",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        }
      />
      {list.isLoading ? (
        <SkeletonRows rows={6} />
      ) : list.error ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState title={mine ? "Nothing is waiting for you" : "No approvals are pending"}>
          {mine
            ? "When a job needs your decision it will show up here, and on Telegram if you have linked it."
            : "Every request has been decided."}
        </EmptyState>
      ) : (
        <div className="max-w-3xl space-y-4">
          {rows.map((a) => {
            const job = jobById.get(a.job_id);
            return (
              <ApprovalCard
                key={a.id}
                approval={a}
                jobText={job?.text}
                stepCount={stepCount(job, a)}
                evidence={job ? evidenceFor(job, a) : undefined}
                waiting={isWaiting(job, a)}
                busy={decide.isPending && decide.variables?.id === a.id}
                error={decide.isError && decide.variables?.id === a.id ? decide.error.message : null}
                onDecide={(approve, reason) => decide.mutate({ id: a.id, approve, reason })}
              />
            );
          })}
        </div>
      )}
    </>
  );
}
