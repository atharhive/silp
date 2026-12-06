import type { LucideIcon } from "lucide-react";

/** One icon set, one stroke: Lucide at 16 px (20 px for page-level), stroke 1.5. */
export function Icon({
  as: Glyph,
  size = 16,
  className,
}: {
  as: LucideIcon;
  size?: 16 | 20;
  className?: string;
}) {
  return <Glyph size={size} strokeWidth={1.5} aria-hidden className={className} />;
}
