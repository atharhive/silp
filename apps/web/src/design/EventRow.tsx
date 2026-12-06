import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { cn } from "@/lib/cn";
import { formatTime, humanize, shortId } from "@/lib/format";
import type { Envelope, SilpEvent } from "@/lib/types";
import { EnvelopeView } from "./EnvelopeView";
import { Icon } from "./Icon";

/** The one-line meaning of an event, in plain words. Falls back to the type name. */
export function summarize(e: SilpEvent): string {
  const p = e.payload;
  const text = (v: unknown): string => (typeof v === "string" ? v : "");
  switch (e.type) {
    case "job_created":
      return text(p["text"]) || "Job created";
    case "job_status_changed":
    case "task_status_changed":
      return `Status: ${humanize(text(p["status"]))}`;
    case "plan_created":
    case "plan_revised":
      return `Plan with ${Array.isArray(p["tasks"]) ? p["tasks"].length : "?"} steps`;
    case "approval_requested":
      return `Approval needed: ${humanize(text(p["action"]))}`;
    case "approval_decided":
      return `${humanize(text(p["status"]))}: ${humanize(text(p["action"]))}`;
    case "handoff_requested":
      return text(p["question"]) || "Needs a person";
    case "skill_started":
      return `Started ${text(p["skill"])}${typeof p["attempt"] === "number" && p["attempt"] > 1 ? ` (attempt ${p["attempt"]})` : ""}`;
    case "skill_finished":
      return `Finished ${text(p["skill"])}: ${text(p["status"])}${typeof p["confidence"] === "number" ? `, ${Math.round(p["confidence"] * 100)}% confident` : ""}`;
    case "task_failed":
      return text(p["error"]) || "A step failed";
    case "policy_updated":
      return "Approval limits changed";
    case "document_uploaded":
      return `Document uploaded (${text(p["kind"]).toUpperCase()})`;
    default:
      return humanize(e.type);
  }
}

function isEnvelope(value: unknown): value is Envelope {
  return typeof value === "object" && value !== null && "claims" in value && "citations" in value;
}

export function EventRow({
  event,
  showJob = false,
  compact = false,
}: {
  event: SilpEvent;
  showJob?: boolean;
  /** Drop the type column, for narrow panels where the summary already says it. */
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <li className="border-b border-line last:border-b-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          "grid w-full items-center gap-x-3 px-3 py-2 text-left hover:bg-surface-2",
          compact ? "grid-cols-[1rem_4.5rem_minmax(0,1fr)]" : "grid-cols-[1rem_4.5rem_minmax(0,11rem)_minmax(0,1fr)]",
        )}
      >
        <Icon as={ChevronRight} className={cn("text-fg-3 transition-transform", open && "rotate-90")} />
        <time dateTime={event.ts} className="num text-xs text-fg-3">
          {formatTime(event.ts)}
        </time>
        {!compact && (
          <span className="num truncate text-xs text-fg-2" title={event.type}>
            {event.type}
          </span>
        )}
        <span className="truncate text-sm text-fg">
          {summarize(event)}
          {showJob && event.job_id && (
            <span className="num ml-2 text-xs text-fg-3">job {shortId(event.job_id)}</span>
          )}
        </span>
      </button>
      {open && (
        <div className="space-y-1 border-t border-line bg-surface-2 px-3 py-2 pl-[3.25rem]">
          <p className="text-xs text-fg-3">
            <span className="num">#{event.seq}</span> by <span className="num">{event.actor}</span>
            {event.task_id && (
              <>
                {" "}
                · task <span className="num">{shortId(event.task_id)}</span>
              </>
            )}
          </p>
          {isEnvelope(event.payload["output_envelope"]) && (
            <div className="py-2">
              <EnvelopeView envelope={event.payload["output_envelope"]} showData={false} />
            </div>
          )}
          <pre className="num scroll-quiet max-h-64 overflow-auto text-xs leading-5 whitespace-pre-wrap text-fg">
            {JSON.stringify(event.payload, null, 2)}
          </pre>
        </div>
      )}
    </li>
  );
}
