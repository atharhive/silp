import * as Popover from "@radix-ui/react-popover";
import { ExternalLink } from "lucide-react";
import { formatDateTime, humanize } from "@/lib/format";
import type { Citation, Claim } from "@/lib/types";
import { Badge } from "./Badge";
import { Icon } from "./Icon";

/** A numbered chip. Click it to read the exact source text the claim rests on. */
export function CitationChip({ citation, n }: { citation: Citation; n: number }) {
  return (
    <Popover.Root>
      <Popover.Trigger
        aria-label={`Source ${n}: ${citation.ref}`}
        className="num inline-flex h-5 min-w-5 items-center justify-center rounded-md border border-line-strong bg-surface-2 px-1 text-xs text-fg-2 hover:text-fg"
      >
        {n}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={6}
          className="z-50 w-96 max-w-[90vw] rounded-md bg-surface p-3 text-sm shadow-pop"
        >
          <div className="mb-2 flex items-center gap-2">
            <Badge>{humanize(citation.kind)}</Badge>
            <span className="num min-w-0 truncate text-xs text-fg-2" title={citation.ref}>
              {citation.ref}
            </span>
          </div>
          <blockquote className="num max-h-48 overflow-auto border-l-2 border-line-strong pl-3 text-xs leading-5 whitespace-pre-wrap text-fg scroll-quiet">
            {citation.snippet}
          </blockquote>
          <div className="mt-2 flex items-center justify-between text-xs text-fg-3">
            <span>Read {formatDateTime(citation.retrieved_at)}</span>
            {citation.url && (
              <a
                href={citation.url}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex items-center gap-1 text-accent-text underline"
              >
                Open source <Icon as={ExternalLink} />
              </a>
            )}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** Claims as plain sentences, each followed by the chips of the sources it cites. */
export function Claims({ claims, citations }: { claims: Claim[]; citations: Citation[] }) {
  if (claims.length === 0) return null;
  const number = new Map(citations.map((c, i) => [c.id, i + 1]));
  return (
    <ul className="space-y-2">
      {claims.map((claim) => (
        <li key={claim.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="text-fg">{claim.text}</span>
          <span className="inline-flex gap-1">
            {claim.citation_ids.map((id) => {
              const citation = citations.find((c) => c.id === id);
              return citation ? (
                <CitationChip key={id} citation={citation} n={number.get(id) ?? 0} />
              ) : null;
            })}
          </span>
        </li>
      ))}
    </ul>
  );
}
