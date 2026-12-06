import { humanize, inr, ms } from "@/lib/format";
import type { Envelope } from "@/lib/types";
import { Badge } from "./Badge";
import { Claims } from "./CitationChip";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { StatusPill } from "./StatusPill";

/** One skill result as a person reads it: what it claims, where each claim comes from, how sure. */
export function EnvelopeView({ envelope, showData = true }: { envelope: Envelope; showData?: boolean }) {
  const usage = envelope.usage;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <StatusPill status={envelope.status} />
        <ConfidenceMeter value={envelope.confidence} breakdown={envelope.confidence_breakdown} />
        <Badge className="num">
          {envelope.skill} {envelope.skill_version}
        </Badge>
        {usage && usage.latency_ms > 0 && (
          <span className="num text-xs text-fg-3">
            {ms(usage.latency_ms)}
            {usage.cost_inr > 0 ? ` · ${inr(usage.cost_inr)}` : ""}
            {usage.model ? ` · ${usage.model}` : ""}
          </span>
        )}
      </div>

      {envelope.handoff && (
        <div className="rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">
          <p>{envelope.handoff.question}</p>
          {envelope.handoff.options.length > 0 && (
            <p className="mt-1 text-xs">Options: {envelope.handoff.options.join(" · ")}</p>
          )}
        </div>
      )}

      {envelope.claims.length > 0 ? (
        <div>
          <h4 className="mb-2 text-xs text-fg-3">What it found, and where from</h4>
          <Claims claims={envelope.claims} citations={envelope.citations} />
        </div>
      ) : (
        <p className="text-sm text-fg-2">This result makes no claims that need a source.</p>
      )}

      {envelope.warnings.length > 0 && (
        <ul className="space-y-1">
          {envelope.warnings.map((w) => (
            <li key={w} className="text-sm text-warning">
              {w}
            </li>
          ))}
        </ul>
      )}

      {showData && Object.keys(envelope.data).length > 0 && (
        <details className="group">
          <summary className="cursor-pointer text-xs text-fg-3 hover:text-fg">
            Full result ({humanize(envelope.skill)})
          </summary>
          <pre className="num scroll-quiet mt-2 max-h-72 overflow-auto rounded-md bg-surface-2 p-3 text-xs leading-5 whitespace-pre-wrap text-fg">
            {JSON.stringify(envelope.data, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}
