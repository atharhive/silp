import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Icon } from "./Icon";

export function EmptyState({
  icon,
  title,
  children,
  action,
}: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-start gap-2 px-4 py-10">
      {icon && <Icon as={icon} size={20} className="text-fg-3" />}
      <h3 className="text-base text-fg">{title}</h3>
      {children && <p className="max-w-prose text-sm text-fg-2">{children}</p>}
      {action && <div className="pt-1">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Something went wrong";
  return (
    <div role="alert" className="flex flex-col items-start gap-2 px-4 py-10">
      <h3 className="text-base text-danger">Could not load this</h3>
      <p className="max-w-prose text-sm text-fg-2">{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="text-sm text-accent-text underline">
          Try again
        </button>
      )}
    </div>
  );
}
