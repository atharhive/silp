import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, EmptyState, ErrorState, PageHeader, Section, SkeletonRows } from "@/design";
import { api } from "@/lib/api";
import { JUMPS, jumpTarget, speedLabel, SPEEDS } from "@/lib/costs";
import { formatDateTime } from "@/lib/format";
import { useMe } from "@/lib/auth";
import { useClock } from "@/lib/queries";
import type { Clock } from "@/lib/types";

/** Simulation only: run a job over days in minutes by speeding up or jumping the clock. */
export function TimeMachine() {
  const me = useMe();
  const clock = useClock();
  const queries = useQueryClient();
  const set = useMutation({
    mutationFn: (body: { speed?: number; jump_to?: string }) => api.post<{ now: string; speed: number }>("/sim/clock", body),
    onSuccess: (r) => {
      queries.setQueryData<Clock>(["clock"], (old) => (old ? { ...old, now: r.now, speed: r.speed } : old));
      void queries.invalidateQueries();
    },
  });

  if (clock.isLoading) return <SkeletonRows rows={4} />;
  if (clock.error || !clock.data) return <ErrorState error={clock.error} onRetry={() => void clock.refetch()} />;
  const c = clock.data;
  if (!c.sim_mode) {
    return (
      <>
        <PageHeader title="Time machine" />
        <EmptyState title="Simulation mode is off">
          Silp is running on real time. Start it with SILP_SIM_MODE=true to speed up or jump the clock for a demo.
        </EmptyState>
      </>
    );
  }
  const admin = me.role === "admin";
  return (
    <>
      <PageHeader title="Time machine" subtitle="Quotes, deliveries and approval escalations all follow this clock." />
      <div className="max-w-2xl space-y-6">
        <Section title="Simulated time">
          <div className="space-y-1 px-4 py-4">
            <p className="num text-xl text-fg" aria-live="polite">
              <time dateTime={c.now}>{formatDateTime(c.now)}</time>
            </p>
            <p className="text-sm text-fg-2">{c.speed === 1 ? "Running in real time" : `Running at ${speedLabel(c.speed)} real time`}</p>
          </div>
        </Section>
        {!admin ? (
          <p className="text-sm text-fg-2">Only an admin can change the clock.</p>
        ) : (
          <>
            <Section title="Speed">
              <div role="group" aria-label="Speed" className="flex flex-wrap gap-2 px-4 py-4">
                {SPEEDS.map((s) => (
                  <Button key={s} aria-pressed={c.speed === s} variant={c.speed === s ? "primary" : "secondary"} disabled={set.isPending} onClick={() => set.mutate({ speed: s })}>
                    {speedLabel(s)}
                  </Button>
                ))}
              </div>
            </Section>
            <Section title="Jump forward">
              <div className="flex flex-wrap gap-2 px-4 py-4">
                {JUMPS.map((j) => (
                  <Button key={j.label} disabled={set.isPending} onClick={() => set.mutate({ jump_to: jumpTarget(c.now, j.ms) })}>
                    {j.label}
                  </Button>
                ))}
              </div>
              <p className="px-4 pb-4 text-sm text-fg-2">Time only moves forward. Anything that was due in the skipped time happens straight away.</p>
            </Section>
          </>
        )}
        {set.error && <p role="alert" className="text-sm text-danger">{set.error.message}</p>}
      </div>
    </>
  );
}
