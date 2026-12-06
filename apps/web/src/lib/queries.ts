import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { useProject } from "./project";
import type { Clock, Overview, SilpEvent } from "./types";

export const useOverview = () =>
  useQuery({ queryKey: ["overview"], queryFn: () => api.get<Overview>("/overview") });

/** Newest-first events across everything the caller may see. */
export const useRecentEvents = (limit = 15) =>
  useQuery({
    queryKey: ["audit", { limit }],
    queryFn: () => api.get<SilpEvent[]>(`/audit?limit=${limit}`),
  });

/** Project id → name, for tables that show which project a row belongs to. */
export function useProjectNames(): (id: string | null | undefined) => string {
  const { projects } = useProject();
  const names = new Map(projects.map((p) => [p.id, p.name]));
  return (id) => (id ? (names.get(id) ?? "—") : "—");
}

export const useClock = () =>
  useQuery({ queryKey: ["clock"], queryFn: () => api.get<Clock>("/clock"), staleTime: 30_000 });
