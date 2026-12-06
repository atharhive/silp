import { cn } from "@/lib/cn";

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden
      className={cn("h-4 rounded-md bg-surface-2", className)}
      style={{
        backgroundImage:
          "linear-gradient(90deg, transparent 0%, var(--line) 50%, transparent 100%)",
        backgroundSize: "200% 100%",
        animation: "silp-shimmer 1.6s linear infinite",
      }}
    />
  );
}

export function SkeletonRows({ rows = 5, className }: { rows?: number; className?: string }) {
  return (
    <div role="status" aria-label="Loading" className={cn("space-y-3 p-4", className)}>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className={i % 3 === 2 ? "w-2/3" : "w-full"} />
      ))}
    </div>
  );
}
