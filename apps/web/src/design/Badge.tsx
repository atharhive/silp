import type { HTMLAttributes } from "react";
import { cn } from "@/lib/cn";
import { TONE_SOFT, type Tone } from "./status";

export function Badge({
  tone = "neutral",
  className,
  ...rest
}: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center rounded-md px-1.5 text-xs font-medium whitespace-nowrap",
        TONE_SOFT[tone],
        className,
      )}
      {...rest}
    />
  );
}
