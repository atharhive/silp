import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { Badge, Button, Claims, ConfidenceMeter, EmptyState, ErrorState, Icon, MoneyCell, PageHeader, Section, SkeletonRows } from "@/design";
import { api, ApiError } from "@/lib/api";
import { lowestPerLine, premiumOverCheapest } from "@/lib/bids";
import { cn } from "@/lib/cn";
import { percent } from "@/lib/format";
import type { Bids as BidsData } from "@/lib/types";
import { useState } from "react";

export function Bids() {
  const { id = "" } = useParams();
  const bids = useQuery({
    queryKey: ["bids", id],
    queryFn: () => api.get<BidsData>(`/jobs/${id}/bids`),
    retry: false,
  });
  const [downloadError, setDownloadError] = useState<string | null>(null);

  if (bids.isLoading) return <SkeletonRows rows={8} />;
  if (bids.error instanceof ApiError && bids.error.status === 404) {
    return (
      <EmptyState
        title="No bid comparison yet"
        action={
          <Link to={`/jobs/${id}`} className="text-sm text-accent-text underline">
            Back to the job
          </Link>
        }
      >
        Quotes are compared after at least two vendors have replied. This page fills in when that step finishes.
      </EmptyState>
    );
  }
  if (bids.error || !bids.data) return <ErrorState error={bids.error} onRetry={() => void bids.refetch()} />;

  const b = bids.data;
  const lowest = lowestPerLine(b);
  const winner = b.recommendation?.vendor_id;
  const winnerName = b.vendors.find((v) => v.id === winner)?.name;
  const lineOf = new Map(b.lines.map((l) => [l.line_id, l]));

  const download = async () => {
    setDownloadError(null);
    try {
      await api.download(`/jobs/${id}/files/${b.artifact_id}`, "bid-comparison.xlsx");
    } catch (e) {
      setDownloadError(e instanceof Error ? e.message : "Download failed");
    }
  };

  return (
    <>
      <PageHeader
        title="Bid comparison"
        subtitle={
          <>
            <Link to={`/jobs/${id}`} className="text-accent-text underline">
              Back to the job
            </Link>
            {b.basis && <span className="ml-3 text-fg-3">{b.basis}</span>}
          </>
        }
        actions={
          b.artifact_id ? (
            <Button onClick={() => void download()}>
              <Icon as={Download} /> Download XLSX
            </Button>
          ) : undefined
        }
      />
      {downloadError && (
        <p role="alert" className="mb-4 text-sm text-danger">
          {downloadError}
        </p>
      )}

      {b.recommendation ? (
        <Section title="Recommendation">
          <div className="space-y-3 px-4 py-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <p className="text-lg text-fg">{winnerName ?? winner}</p>
              <ConfidenceMeter value={b.recommendation.confidence || b.confidence} />
            </div>
            <p className="max-w-3xl text-sm text-fg-2">{b.recommendation.rationale}</p>
            {b.warnings.map((w) => (
              <p key={w} className="text-sm text-warning">
                {w}
              </p>
            ))}
          </div>
        </Section>
      ) : (
        <div className="rounded-md bg-warning-soft px-4 py-3 text-sm text-warning">
          No vendor quoted every line, so Silp cannot recommend one yet.
          {b.warnings.map((w) => (
            <p key={w}>{w}</p>
          ))}
        </div>
      )}

      <div className="mt-6">
        <Section title="Landed cost by line">
          <div className="overflow-x-auto scroll-quiet">
            <table aria-label="Bid comparison" className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs text-fg-3">
                  <th scope="col" className="h-10 min-w-56 px-3 font-normal">
                    Line
                  </th>
                  {b.vendors.map((v) => (
                    <th key={v.id} scope="col" className={cn("min-w-40 px-3 text-right font-normal", v.id === winner && "text-fg")}>
                      <span className="block text-sm text-fg">{v.name}</span>
                      {v.id === winner && <Badge tone="live">Recommended</Badge>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {b.rows.map((row) => {
                  const line = lineOf.get(row.line_id);
                  return (
                    <tr key={row.line_id} className="h-10 border-b border-line">
                      <th scope="row" className="px-3 text-left font-normal">
                        <span className="num mr-2 text-xs text-fg-3">{row.line_id}</span>
                        <span className="text-fg">{line?.description ?? ""}</span>
                        {line?.quantity !== undefined && (
                          <span className="num ml-2 text-xs text-fg-3">
                            {line.quantity} {line.unit}
                          </span>
                        )}
                      </th>
                      {b.vendors.map((v) => {
                        const cell = row.per_vendor[v.id];
                        const gap = !cell || cell.landed_total === null;
                        return (
                          <td
                            key={v.id}
                            className={cn(
                              "px-3",
                              gap && "bg-danger-soft",
                              !gap && lowest.get(row.line_id) === v.id && "bg-success-soft",
                            )}
                          >
                            {gap ? (
                              <span className="block text-right text-xs text-danger">Not quoted</span>
                            ) : (
                              <MoneyCell value={cell.landed_total} />
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="h-10 border-b border-line">
                  <th scope="row" className="px-3 text-left font-medium text-fg">
                    Landed total
                  </th>
                  {b.vendors.map((v) => (
                    <td key={v.id} className="px-3">
                      <MoneyCell value={v.total_inr} strong />
                      {v.complete && (
                        <span className="num block text-right text-xs text-fg-3">
                          {(() => {
                            const premium = premiumOverCheapest(b, v.id);
                            return premium === null ? "" : premium === 0 ? "lowest complete bid" : `+${percent(premium)} vs lowest`;
                          })()}
                        </span>
                      )}
                    </td>
                  ))}
                </tr>
                <tr className="h-9 border-b border-line">
                  <th scope="row" className="px-3 text-left font-normal text-fg-2">
                    Longest lead time
                  </th>
                  {b.vendors.map((v) => (
                    <td key={v.id} className="num px-3 text-right text-fg">
                      {v.lead_time_days === null ? "—" : `${v.lead_time_days} days`}
                    </td>
                  ))}
                </tr>
                <tr className="h-9">
                  <th scope="row" className="px-3 text-left font-normal text-fg-2">
                    Lines not quoted
                  </th>
                  {b.vendors.map((v) => (
                    <td key={v.id} className={cn("num px-3 text-right", v.gaps.length ? "bg-danger-soft text-danger" : "text-fg")}>
                      {v.gaps.length ? v.gaps.join(", ") : "None"}
                    </td>
                  ))}
                </tr>
              </tfoot>
            </table>
          </div>
        </Section>
      </div>

      {b.claims.length > 0 && (
        <div className="mt-6">
          <Section title="Why, and from what">
            <div className="px-4 py-3">
              <Claims claims={b.claims} citations={b.citations} />
            </div>
          </Section>
        </div>
      )}
    </>
  );
}
