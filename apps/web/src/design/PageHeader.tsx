import type { ReactNode } from "react";

/** Page title, one plain line of context, and the page's actions. */
export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-3 pb-4">
      <div className="min-w-0">
        <h1 className="text-xl text-fg">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-fg-2">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </header>
  );
}

/** A titled region on a page. A hairline above, no box around it. */
export function Section({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-md border border-line bg-surface">
      <div className="flex h-10 items-center justify-between border-b border-line px-3">
        <h2 className="text-sm text-fg">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="num inline-flex h-5 min-w-5 items-center justify-center rounded-md border border-line-strong bg-surface-2 px-1 text-xs text-fg-2">
      {children}
    </kbd>
  );
}
