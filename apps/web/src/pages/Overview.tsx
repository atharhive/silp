import { Link, useNavigate } from "react-router-dom";
import {
  Badge,
  DataTable,
  EmptyState,
  ErrorState,
  EventRow,
  MoneyCell,
  PageHeader,
  Section,
  SkeletonRows,
  StatusPill,
  type Column,
} from "@/design";
import { TONE_DOT, type Tone } from "@/design/status";
import { cn } from "@/lib/cn";
import { ago, formatDate, humanize, inr, shortId } from "@/lib/format";
import { useProject } from "@/lib/project";
import { useOverview, useProjectNames, useRecentEvents } from "@/lib/queries";
import type { Alert, JobSummary } from "@/lib/types";

const SEVERITY: Record<Alert["severity"], Tone> = { attention: "warning", warning: "warning", danger: "danger" };

export function Overview() {
  const { current } = useProject();
  const overview = useOverview();
  const events = useRecentEvents(15);
  const projectName = useProjectNames();
  const navigate = useNavigate();

  if (overview.isLoading) return <SkeletonRows rows={8} />;
  if (overview.error || !overview.data) return <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />;

  const inProject = <T extends { project_id?: string | null }>(rows: T[]): T[] =>
    current ? rows.filter((r) => r.project_id === current.id) : rows;
  const o = overview.data;
  const jobs = inProject(o.active_jobs);
  const approvals = inProject(o.approvals_mine);
  const alerts = inProject(o.alerts);
  const activity = inProject(events.data ?? []);

  const columns: Column<JobSummary>[] = [
    {
      key: "text",
      header: "Job",
      render: (j) => (
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="max-w-[10rem] truncate text-fg">{j.text}</span>
          <span className="num text-xs text-fg-3">{shortId(j.id)}</span>
        </span>
      ),
      sortValue: (j) => j.text,
    },
    ...(current
      ? []
      : [{ key: "project", header: "Project", render: (j: JobSummary) => projectName(j.project_id), sortValue: (j: JobSummary) => projectName(j.project_id) }]),
    { key: "status", header: "Status", render: (j) => <StatusPill status={j.status} />, sortValue: (j) => j.status },
    {
      key: "progress",
      header: "Steps",
      align: "right",
      render: (j) => (j.tasks_total ? `${j.tasks_done} / ${j.tasks_total}` : "—"),
      sortValue: (j) => (j.tasks_total ? j.tasks_done / j.tasks_total : 0),
    },
    {
      key: "started",
      header: "Started",
      align: "right",
      render: (j) => <span className="text-fg-2">{ago(j.created_at, new Date(o.now))}</span>,
      sortValue: (j) => j.created_at,
    },
  ];

  return (
    <>
      <PageHeader title="Overview" subtitle={`${formatDate(o.now)}${current ? ` · ${current.name}` : " · All projects"}`} />

      <dl className="mb-6 grid grid-cols-2 divide-x divide-line rounded-md border border-line bg-surface lg:grid-cols-4">
        <Figure label="Active jobs" value={String(jobs.length)} />
        <Figure
          label="Waiting for you"
          value={String(approvals.length)}
          hint={approvals.length > 0 ? <Link to="/approvals" className="text-accent-text underline">Review</Link> : undefined}
        />
        <Figure label="Model spend today" value={inr(o.spend_today_inr)} hint="all projects" />
        <Figure label="Alerts" value={String(alerts.length)} />
      </dl>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-6">
          <Section title="Active jobs">
            <DataTable
              label="Active jobs"
              columns={columns}
              rows={jobs}
              rowKey={(j) => j.id}
              onRowClick={(j) => navigate(`/jobs/${j.id}`)}
              empty={
                <EmptyState title="No jobs are running">
                  Start one from Telegram, the API or the Jobs page and it will appear here.
                </EmptyState>
              }
            />
          </Section>

          <Section title="Waiting for your decision" action={<Link to="/approvals" className="text-sm text-accent-text underline">Open inbox</Link>}>
            {approvals.length === 0 ? (
              <p className="px-4 py-6 text-sm text-fg-2">Nothing needs your approval right now.</p>
            ) : (
              <ul>
                {approvals.slice(0, 5).map((a) => (
                  <li key={a.id} className="flex items-center gap-3 border-b border-line px-3 py-2 last:border-b-0">
                    <Link to="/approvals" className="min-w-0 flex-1 truncate text-sm text-fg hover:underline">
                      {humanize(a.action)}
                    </Link>
                    <Badge>{humanize(a.required_role)}</Badge>
                    <span className="w-28">
                      <MoneyCell value={a.amount_inr} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>

        <div className="min-w-0 space-y-6">
          <Section title="Risk alerts">
            {alerts.length === 0 ? (
              <p className="px-4 py-6 text-sm text-fg-2">No lead-time risks or failures to report.</p>
            ) : (
              <ul>
                {alerts.map((a) => (
                  <li key={a.seq} className="flex gap-2.5 border-b border-line px-3 py-2.5 last:border-b-0">
                    <span aria-hidden className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", TONE_DOT[SEVERITY[a.severity]])} />
                    <div className="min-w-0">
                      <p className="text-sm text-fg">{a.title}</p>
                      <p className="text-xs text-fg-3">
                        {a.job_id ? (
                          <Link to={`/jobs/${a.job_id}`} className="num hover:underline">
                            job {shortId(a.job_id)}
                          </Link>
                        ) : null}{" "}
                        · {ago(a.ts, new Date(o.now))}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section title="Activity">
            {events.isLoading ? (
              <SkeletonRows rows={5} />
            ) : activity.length > 0 ? (
              <ul aria-label="Recent activity">
                {activity.map((e) => (
                  <EventRow key={e.seq} event={e} showJob compact />
                ))}
              </ul>
            ) : (
              <p className="px-4 py-6 text-sm text-fg-2">Nothing has happened yet.</p>
            )}
          </Section>
        </div>
      </div>
    </>
  );
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: React.ReactNode }) {
  return (
    <div className="px-4 py-3">
      <dt className="text-xs text-fg-3">{label}</dt>
      <dd className="num mt-1 text-2xl text-fg">{value}</dd>
      <p className="mt-0.5 h-4 text-xs text-fg-3">{hint}</p>
    </div>
  );
}
