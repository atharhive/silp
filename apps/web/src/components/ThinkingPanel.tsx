import { summarize } from "@/design/EventRow";
import { TONE_DOT, TONE_TEXT } from "@/design/status";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";
import { describeNow } from "@/lib/jobs";
import type { Job, SilpEvent } from "@/lib/types";

/** What the agent is doing now, and the last few things it did. Updates as events arrive. */
export function ThinkingPanel({ job, events }: { job: Job; events: SilpEvent[] }) {
  const now = describeNow(job, events);
  const tail = events.slice(-5).reverse();
  return (
    <div aria-live="polite" className="space-y-3 px-4 py-3">
      <div className="flex items-start gap-2.5">
        <span
          aria-hidden
          className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", TONE_DOT[now.tone])}
          style={now.tone === "live" ? { animation: "silp-pulse 1.6s ease-in-out infinite" } : undefined}
        />
        <div className="min-w-0">
          <p className={cn("text-sm", TONE_TEXT[now.tone === "live" ? "live" : now.tone])}>{now.headline}</p>
          {now.detail && <p className="text-sm text-fg-2">{now.detail}</p>}
        </div>
      </div>
      {tail.length > 0 && (
        <ul aria-label="Latest steps" className="space-y-1 border-t border-line pt-2">
          {tail.map((e) => (
            <li key={e.seq} className="flex items-baseline gap-3 text-xs">
              <time dateTime={e.ts} className="num w-16 shrink-0 text-fg-3">
                {formatTime(e.ts)}
              </time>
              <span className="truncate text-fg-2">{summarize(e)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
