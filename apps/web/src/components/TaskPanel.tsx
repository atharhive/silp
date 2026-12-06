import { X } from "lucide-react";
import { Button, EnvelopeView, EmptyState, Icon, StatusPill } from "@/design";
import { humanize } from "@/lib/format";
import type { Task } from "@/lib/types";

/** The selected step: what it is, its state and its result with sources. */
export function TaskPanel({ task, onClose }: { task: Task; onClose: () => void }) {
  return (
    <aside aria-label={`Step ${task.skill}`} className="space-y-4 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="num text-base text-fg">{task.skill}</h3>
          <p className="text-sm text-fg-2">{task.description}</p>
        </div>
        <Button variant="ghost" size="sm" aria-label="Close step" onClick={onClose}>
          <Icon as={X} />
        </Button>
      </div>
      <div className="flex items-center gap-4 text-sm">
        <StatusPill status={task.status} />
        <span className="text-fg-3">{humanize(task.type)}</span>
        {task.attempts > 1 && <span className="text-fg-3">{task.attempts} attempts</span>}
      </div>
      {task.envelope ? (
        <EnvelopeView envelope={task.envelope} />
      ) : (
        <EmptyState title="No result yet">
          This step has not produced a result. It will appear here when the step finishes.
        </EmptyState>
      )}
    </aside>
  );
}
