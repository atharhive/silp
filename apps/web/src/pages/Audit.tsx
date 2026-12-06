import { useInfiniteQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { Button, EmptyState, ErrorState, EventRow, Field, Icon, Input, PageHeader, Section, Select, SkeletonRows } from "@/design";
import { api } from "@/lib/api";
import { distinct } from "@/lib/jobs";
import { useProject } from "@/lib/project";
import type { SilpEvent } from "@/lib/types";

const PAGE = 100;

export function Audit() {
  const { current } = useProject();
  const [type, setType] = useState("");
  const [actor, setActor] = useState("");
  const [job, setJob] = useState("");
  const [error, setError] = useState<string | null>(null);

  const query = (extra: Record<string, string | number> = {}) => {
    const q = new URLSearchParams();
    if (type) q.set("type", type);
    if (actor.trim()) q.set("actor", actor.trim());
    if (job.trim()) q.set("job_id", job.trim());
    for (const [k, v] of Object.entries(extra)) q.set(k, String(v));
    return q.toString();
  };

  const log = useInfiniteQuery({
    queryKey: ["audit", "log", { type, actor, job }],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => api.get<SilpEvent[]>(`/audit?${query({ limit: PAGE, ...(pageParam ? { before_seq: pageParam } : {}) })}`),
    getNextPageParam: (last) => (last.length === PAGE ? last[last.length - 1]?.seq : undefined),
  });
  const all = log.data?.pages.flat() ?? [];
  const events = current ? all.filter((e) => !e.project_id || e.project_id === current.id) : all;
  const types = distinct([...all.map((e) => e.type), ...(type ? [type] : [])]);

  const exportCsv = async () => {
    setError(null);
    try {
      await api.download(`/audit.csv?${query()}`, "silp-audit.csv");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Export failed");
    }
  };

  return (
    <>
      <PageHeader
        title="Audit log"
        subtitle="Every event, newest first: who did what, and when. Events are never edited or deleted."
        actions={
          <Button onClick={() => void exportCsv()}>
            <Icon as={Download} /> Export CSV
          </Button>
        }
      />
      {error && (
        <p role="alert" className="mb-4 text-sm text-danger">
          {error}
        </p>
      )}
      <Section title="Events">
        <div className="flex flex-wrap items-end gap-3 border-b border-line px-3 py-2">
          <Field label="Type">
            {(props) => (
              <Select {...props} value={type} onChange={(e) => setType(e.target.value)} className="w-52">
                <option value="">All types</option>
                {types.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Actor">
            {(props) => <Input {...props} value={actor} onChange={(e) => setActor(e.target.value)} placeholder="user id" className="num w-52" />}
          </Field>
          <Field label="Job">
            {(props) => <Input {...props} value={job} onChange={(e) => setJob(e.target.value)} placeholder="job id" className="num w-52" />}
          </Field>
        </div>
        {log.isLoading ? (
          <SkeletonRows rows={8} />
        ) : log.error ? (
          <ErrorState error={log.error} onRetry={() => void log.refetch()} />
        ) : events.length === 0 ? (
          <EmptyState title="No events match">Clear a filter to see everything.</EmptyState>
        ) : (
          <>
            <ul aria-label="Audit events">
              {events.map((e) => (
                <EventRow key={e.seq} event={e} showJob />
              ))}
            </ul>
            {log.hasNextPage && (
              <div className="border-t border-line p-3">
                <Button loading={log.isFetchingNextPage} onClick={() => void log.fetchNextPage()}>
                  Load older events
                </Button>
              </div>
            )}
          </>
        )}
      </Section>
    </>
  );
}
