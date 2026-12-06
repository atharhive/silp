import { useQuery } from "@tanstack/react-query";
import { Badge, EmptyState, ErrorState, PageHeader, Section, SkeletonRows } from "@/design";
import { api } from "@/lib/api";
import { shares } from "@/lib/costs";
import { humanize, inr, ms, shortId } from "@/lib/format";
import type { Costs as CostsData } from "@/lib/types";

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3">
      <p className="text-xs text-fg-3">{label}</p>
      <p className="num text-xl text-fg">{value}</p>
      {note && <p className="num text-xs text-fg-3">{note}</p>}
    </div>
  );
}

/** Rows of label, a proportional bar and a rupee amount. Bars are decoration; the numbers carry the data. */
function Bars({ rows, label }: { rows: { key: string; value: number; name?: string }[]; label: string }) {
  const widths = shares(rows.map((r) => r.value));
  if (rows.length === 0) return <p className="px-4 py-6 text-sm text-fg-2">Nothing has been spent yet.</p>;
  return (
    <ul aria-label={label} className="space-y-2 px-4 py-3">
      {rows.map((r, i) => (
        <li key={r.key} className="grid grid-cols-[minmax(0,12rem)_1fr_6rem] items-center gap-3 text-sm">
          <span className="truncate text-fg" title={r.name ?? r.key}>
            {r.name ?? r.key}
          </span>
          <span aria-hidden className="h-2 rounded-md bg-surface-2">
            <span className="block h-2 rounded-md bg-accent" style={{ width: `${Math.max(2, (widths[i] ?? 0) * 100)}%` }} />
          </span>
          <span className="num text-right text-fg">{inr(r.value)}</span>
        </li>
      ))}
    </ul>
  );
}

export function Costs() {
  const costs = useQuery({ queryKey: ["costs"], queryFn: () => api.get<CostsData>("/metrics/costs") });
  if (costs.isLoading) return <SkeletonRows rows={8} />;
  if (costs.error || !costs.data) return <ErrorState error={costs.error} onRetry={() => void costs.refetch()} />;
  const c = costs.data;
  const latency = c.latency_ms;
  return (
    <>
      <PageHeader title="Costs and performance" subtitle="What the model calls cost, and how fast they are. Cloud calls are priced; offline calls on this machine are free." />
      {c.calls === 0 ? (
        <EmptyState title="No model calls yet">Spend and speed show up here once Silp has planned or run something.</EmptyState>
      ) : (
        <div className="space-y-6">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile label="Total spend" value={inr(c.total_inr)} note={`$${c.total_usd.toFixed(2)}`} />
            <Tile label="Model calls" value={String(c.calls)} note={c.failed_calls ? `${c.failed_calls} failed` : "none failed"} />
            <Tile label="Median response" value={ms(latency.p50)} />
            <Tile label="Slowest 5% of responses" value={ms(latency.p95)} />
          </div>

          <Section title="Spend per day">
            <Bars label="Spend per day" rows={c.by_day.map((d) => ({ key: d.day, value: d.cost_inr }))} />
          </Section>

          <div className="grid gap-6 lg:grid-cols-2">
            <Section title="By provider">
              <ul aria-label="Spend by provider" className="divide-y divide-line">
                {c.by_provider.map((p) => (
                  <li key={p.provider} className="flex items-center gap-3 px-4 py-2 text-sm">
                    <span className="flex-1 text-fg">{p.provider}</span>
                    <Badge tone={p.mode === "offline" ? "neutral" : "live"}>{p.mode === "offline" ? "Offline, free" : "Cloud"}</Badge>
                    <span className="num w-16 text-right text-fg-2">{p.calls} calls</span>
                    <span className="num w-24 text-right text-fg">{inr(p.cost_inr)}</span>
                  </li>
                ))}
              </ul>
            </Section>
            <Section title="By skill">
              <Bars label="Spend by skill" rows={c.by_skill.map((s) => ({ key: s.key, value: s.cost_inr, name: humanize(s.key) }))} />
            </Section>
          </div>

          <Section title="Most expensive jobs">
            <Bars label="Spend by job" rows={c.by_job.slice(0, 10).map((j) => ({ key: j.key, value: j.cost_inr, name: `Job ${shortId(j.key)}` }))} />
          </Section>

          <Section title="Speed by model">
            <div className="overflow-x-auto">
              <table aria-label="Speed by model" className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-xs text-fg-3">
                    <th scope="col" className="h-9 px-4 font-normal">Model</th>
                    <th scope="col" className="px-3 text-right font-normal">Calls</th>
                    <th scope="col" className="px-3 text-right font-normal">Median</th>
                    <th scope="col" className="px-3 text-right font-normal">Slowest 5%</th>
                    <th scope="col" className="px-4 text-right font-normal">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {latency.by_model.map((m) => {
                    const spend = c.by_model.find((x) => x.model === m.model);
                    return (
                      <tr key={m.model} className="h-9 border-b border-line last:border-b-0">
                        <th scope="row" className="num px-4 text-left font-normal text-fg">{m.model}</th>
                        <td className="num px-3 text-right text-fg-2">{m.calls}</td>
                        <td className="num px-3 text-right text-fg">{ms(m.p50)}</td>
                        <td className="num px-3 text-right text-fg">{ms(m.p95)}</td>
                        <td className="num px-4 text-right text-fg">{spend ? inr(spend.cost_inr) : "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Section>
        </div>
      )}
    </>
  );
}
