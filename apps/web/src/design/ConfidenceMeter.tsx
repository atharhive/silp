import * as Popover from "@radix-ui/react-popover";
import { cn } from "@/lib/cn";
import { percent } from "@/lib/format";
import type { ConfidenceBreakdown } from "@/lib/types";

const SEGMENTS = 10;
const PARTS: [keyof ConfidenceBreakdown, string][] = [
  ["source_coverage", "Source coverage"],
  ["grounding", "Grounding"],
  ["self_consistency", "Self-consistency"],
  ["parse_quality", "Parse quality"],
];

export function confidenceTone(value: number): "success" | "warning" | "danger" {
  return value >= 0.8 ? "success" : value >= 0.6 ? "warning" : "danger";
}
const FILL = { success: "bg-success", warning: "bg-warning", danger: "bg-danger" } as const;

/** Ten ticks and a figure. Click for the four parts the score is built from. */
export function ConfidenceMeter({
  value,
  breakdown,
  className,
}: {
  value: number;
  breakdown?: ConfidenceBreakdown;
  className?: string;
}) {
  const filled = Math.round(value * SEGMENTS);
  const tone = confidenceTone(value);
  const meter = (
    <>
      <span aria-hidden className="flex gap-px">
        {Array.from({ length: SEGMENTS }, (_, i) => (
          <span
            key={i}
            className={cn("h-3 w-1 rounded-[1px]", i < filled ? FILL[tone] : "bg-line-strong")}
          />
        ))}
      </span>
      <span className="num text-sm text-fg">{percent(value)}</span>
    </>
  );
  const label = `Confidence ${percent(value)}`;
  if (!breakdown) {
    return (
      <span role="img" aria-label={label} className={cn("inline-flex items-center gap-2", className)}>
        {meter}
      </span>
    );
  }
  return (
    <Popover.Root>
      <Popover.Trigger
        aria-label={`${label}, show how it is built`}
        className={cn("inline-flex items-center gap-2 rounded-md", className)}
      >
        {meter}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={6}
          className="z-50 w-64 rounded-md bg-surface p-3 text-sm shadow-pop"
        >
          <p className="mb-2 text-fg-2">How this score is built</p>
          <dl className="space-y-1.5">
            {PARTS.map(([key, name]) => (
              <div key={key} className="flex items-center justify-between gap-4">
                <dt className="text-fg-2">{name}</dt>
                <dd className="num text-fg">{percent(breakdown[key])}</dd>
              </div>
            ))}
          </dl>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
