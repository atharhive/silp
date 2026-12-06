import { Check, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { humanize, shortId } from "@/lib/format";
import type { Approval, Citation, Claim, ConfidenceBreakdown } from "@/lib/types";
import { Button } from "./Button";
import { Claims } from "./CitationChip";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { Textarea } from "./Field";
import { Icon } from "./Icon";
import { MoneyCell } from "./MoneyCell";

export interface Evidence {
  headline?: ReactNode;
  claims: Claim[];
  citations: Citation[];
  confidence?: number;
  breakdown?: ConfidenceBreakdown;
  warnings?: string[];
}

interface Props {
  approval: Approval;
  jobText?: string;
  stepCount?: number;
  evidence?: Evidence;
  busy?: boolean;
  error?: string | null;
  /** True once the earlier steps are approved. Later steps wait their turn. */
  waiting?: boolean;
  onDecide: (approve: boolean, reason: string) => void;
}

/** What is being asked, how much, on what evidence, and the two buttons. Reject needs a reason. */
export function ApprovalCard({
  approval,
  jobText,
  stepCount,
  evidence,
  busy,
  error,
  waiting,
  onDecide,
}: Props) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const canDecide = approval.can_decide !== false && !waiting;
  return (
    <article
      aria-label={`${humanize(approval.action)} approval`}
      className="rounded-md border border-line bg-surface"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h3 className="text-base text-fg">{humanize(approval.action)}</h3>
          {jobText && <p className="truncate text-sm text-fg-2">{jobText}</p>}
        </div>
        <div className="flex items-center gap-3">
          {approval.amount_inr !== null && (
            <MoneyCell value={approval.amount_inr} strong className="text-lg" />
          )}
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 px-4 py-3 text-sm md:grid-cols-4">
        <Meta label="Needs">{humanize(approval.required_role)}</Meta>
        <Meta label="Step">
          {approval.step_index + 1}
          {stepCount ? ` of ${stepCount}` : ""}
        </Meta>
        <Meta label="Job">
          <Link to={`/jobs/${approval.job_id}`} className="num text-accent-text underline">
            {shortId(approval.job_id)}
          </Link>
        </Meta>
        <Meta label="Confidence">
          {evidence?.confidence !== undefined ? (
            <ConfidenceMeter value={evidence.confidence} breakdown={evidence.breakdown} />
          ) : (
            "—"
          )}
        </Meta>
      </dl>

      {evidence && (evidence.claims.length > 0 || evidence.headline) && (
        <div className="space-y-3 border-t border-line px-4 py-3">
          {evidence.headline && <p className="text-sm text-fg">{evidence.headline}</p>}
          <Claims claims={evidence.claims} citations={evidence.citations} />
          {evidence.warnings && evidence.warnings.length > 0 && (
            <ul className="space-y-1">
              {evidence.warnings.map((w) => (
                <li key={w} className="text-sm text-warning">
                  {w}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="border-t border-line px-4 py-3">
        {waiting ? (
          <p className="text-sm text-fg-2">Waiting for the earlier step to be approved.</p>
        ) : !canDecide ? (
          <p className="text-sm text-fg-2">
            You cannot decide this one: it needs {humanize(approval.required_role).toLowerCase()}
            {approval.amount_limited ? " approval within their limit" : " approval"}.
          </p>
        ) : rejecting ? (
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (reason.trim()) onDecide(false, reason.trim());
            }}
          >
            <label htmlFor={`reason-${approval.id}`} className="block text-sm text-fg">
              Reason for rejecting
            </label>
            <Textarea
              id={`reason-${approval.id}`}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              autoFocus
              required
            />
            <div className="flex gap-2">
              <Button variant="danger" type="submit" loading={busy} disabled={!reason.trim()}>
                <Icon as={X} /> Reject
              </Button>
              <Button variant="ghost" onClick={() => setRejecting(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <div className="flex gap-2">
            <Button variant="primary" loading={busy} onClick={() => onDecide(true, "")}>
              <Icon as={Check} /> Approve
            </Button>
            <Button variant="secondary" onClick={() => setRejecting(true)}>
              <Icon as={X} /> Reject
            </Button>
          </div>
        )}
        {error && (
          <p role="alert" className="mt-2 text-sm text-danger">
            {error}
          </p>
        )}
      </div>
    </article>
  );
}

function Meta({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-fg-3">{label}</dt>
      <dd className="mt-0.5 text-fg">{children}</dd>
    </div>
  );
}
