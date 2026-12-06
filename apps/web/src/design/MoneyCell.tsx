import { cn } from "@/lib/cn";
import { inr, inrShort } from "@/lib/format";

/** A rupee figure: mono, tabular, right-aligned. `short` shows lakh/crore, full figure on hover. */
export function MoneyCell({
  value,
  short = false,
  strong = false,
  className,
}: {
  value: number | null | undefined;
  short?: boolean;
  strong?: boolean;
  className?: string;
}) {
  const full = inr(value);
  return (
    <span
      className={cn("num block text-right whitespace-nowrap", strong && "font-medium", className)}
      title={short ? full : undefined}
    >
      {short && value !== null && value !== undefined ? inrShort(value) : full}
    </span>
  );
}
