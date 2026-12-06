import { EmptyState, EventRow, Select } from "@/design";
import { distinct, filterEvents, type EventFilter } from "@/lib/jobs";
import type { SilpEvent } from "@/lib/types";

/** Every event of the job, oldest first, filterable by type and by who did it. */
export function Timeline({
  events,
  filter,
  onFilter,
}: {
  events: SilpEvent[];
  filter: EventFilter;
  onFilter: (f: EventFilter) => void;
}) {
  const shown = filterEvents(events, filter);
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-3 py-2">
        <label className="flex items-center gap-2 text-sm text-fg-2">
          Type
          <Select value={filter.type} onChange={(e) => onFilter({ ...filter, type: e.target.value })} className="w-48">
            <option value="">All types</option>
            {distinct(events.map((e) => e.type)).map((t) => (
              <option key={t}>{t}</option>
            ))}
          </Select>
        </label>
        <label className="flex items-center gap-2 text-sm text-fg-2">
          Actor
          <Select value={filter.actor} onChange={(e) => onFilter({ ...filter, actor: e.target.value })} className="w-48">
            <option value="">Everyone</option>
            {distinct(events.map((e) => e.actor)).map((a) => (
              <option key={a}>{a}</option>
            ))}
          </Select>
        </label>
        <span className="num ml-auto text-xs text-fg-3">
          {shown.length} of {events.length}
        </span>
      </div>
      {shown.length === 0 ? (
        <EmptyState title="No events match">Clear a filter to see everything that happened.</EmptyState>
      ) : (
        <ul aria-label="Job timeline">
          {shown.map((e) => (
            <EventRow key={e.seq} event={e} />
          ))}
        </ul>
      )}
    </div>
  );
}
