import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Icon } from "./Icon";
import { EmptyState } from "./EmptyState";
import { SkeletonRows } from "./Skeleton";

export interface Column<T> {
  key: string;
  header: string;
  /** Numbers and money are right-aligned; everything else left. */
  align?: "left" | "right";
  width?: string;
  render: (row: T) => ReactNode;
  /** When given, the header sorts by this value. */
  sortValue?: (row: T) => string | number | null;
  mono?: boolean;
}

interface Props<T> {
  columns: Column<T>[];
  rows: T[] | undefined;
  rowKey: (row: T) => string;
  label: string;
  loading?: boolean;
  empty?: ReactNode;
  onRowClick?: (row: T) => void;
  rowClassName?: (row: T) => string | undefined;
}

/** A dense, aligned table. Headers sort when a column says how; rows open when asked to. */
export function DataTable<T>({
  columns,
  rows,
  rowKey,
  label,
  loading,
  empty,
  onRowClick,
  rowClassName,
}: Props<T>) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const sorted = useMemo(() => {
    const col = columns.find((c) => c.key === sort?.key);
    if (!rows || !col?.sortValue || !sort) return rows;
    const value = col.sortValue;
    return [...rows].sort((a, b) => {
      const x = value(a);
      const y = value(b);
      if (x === y) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      return (x < y ? -1 : 1) * sort.dir;
    });
  }, [rows, columns, sort]);

  if (loading) return <SkeletonRows />;
  if (!sorted || sorted.length === 0) {
    return <>{empty ?? <EmptyState title="Nothing here yet" />}</>;
  }
  return (
    <div className="overflow-x-auto scroll-quiet">
      <table aria-label={label} className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-line text-left text-xs text-fg-3">
            {columns.map((c) => {
              const active = sort?.key === c.key;
              return (
                <th
                  key={c.key}
                  scope="col"
                  style={{ width: c.width }}
                  aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : undefined}
                  className={cn("h-8 px-3 font-normal whitespace-nowrap", c.align === "right" && "text-right")}
                >
                  {c.sortValue ? (
                    <button
                      type="button"
                      onClick={() =>
                        setSort(
                          active && sort.dir === 1
                            ? { key: c.key, dir: -1 }
                            : active
                              ? null
                              : { key: c.key, dir: 1 },
                        )
                      }
                      className={cn(
                        "inline-flex items-center gap-1 rounded-md hover:text-fg",
                        c.align === "right" && "flex-row-reverse",
                      )}
                    >
                      {c.header}
                      {active && <Icon as={sort.dir === 1 ? ArrowUp : ArrowDown} />}
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((row) => (
            <tr
              key={rowKey(row)}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              onKeyDown={
                onRowClick
                  ? (e) => {
                      if (e.key === "Enter") onRowClick(row);
                    }
                  : undefined
              }
              tabIndex={onRowClick ? 0 : undefined}
              className={cn(
                "h-9 border-b border-line last:border-b-0",
                onRowClick && "cursor-pointer hover:bg-surface-2",
                rowClassName?.(row),
              )}
            >
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={cn(
                    "px-3 align-middle whitespace-nowrap",
                    c.align === "right" && "text-right",
                    (c.mono || c.align === "right") && "num",
                  )}
                >
                  {c.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
