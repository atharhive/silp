import { cn } from "@/lib/cn";
import { statusSpec, TONE_DOT, TONE_TEXT } from "./status";

/** A small dot and a word. Never a coloured block. Live states pulse; nothing else moves. */
export function StatusPill({ status, className }: { status: string; className?: string }) {
  const { tone, label } = statusSpec(status);
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-sm", TONE_TEXT[tone], className)}>
      <span
        aria-hidden
        className={cn("size-1.5 rounded-full", TONE_DOT[tone])}
        style={tone === "live" ? { animation: "silp-pulse 1.6s ease-in-out infinite" } : undefined}
      />
      {label}
    </span>
  );
}
