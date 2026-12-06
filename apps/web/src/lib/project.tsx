import { useQuery } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { api } from "./api";
import type { Project } from "./types";

const STORAGE = "silp.project";

interface ProjectValue {
  projects: Project[];
  loading: boolean;
  /** The project the pages are filtered to, or null for all of them. */
  current: Project | null;
  select: (id: string | null) => void;
}

const ProjectContext = createContext<ProjectValue | null>(null);

export function ProjectProvider({ children }: { children: ReactNode }) {
  const { data, isLoading } = useQuery({ queryKey: ["projects"], queryFn: () => api.get<Project[]>("/projects") });
  const [selected, setSelected] = useState<string | null>(() => {
    try {
      return localStorage.getItem(STORAGE);
    } catch {
      return null;
    }
  });
  const select = useCallback((id: string | null) => {
    setSelected(id);
    try {
      if (id) localStorage.setItem(STORAGE, id);
      else localStorage.removeItem(STORAGE);
    } catch {
      /* private mode: the choice just lasts for this visit */
    }
  }, []);
  const value = useMemo<ProjectValue>(() => {
    const projects = data ?? [];
    return {
      projects,
      loading: isLoading,
      current: projects.find((p) => p.id === selected) ?? null,
      select,
    };
  }, [data, isLoading, selected, select]);
  return <ProjectContext.Provider value={value}>{children}</ProjectContext.Provider>;
}

export function useProject(): ProjectValue {
  const ctx = useContext(ProjectContext);
  if (!ctx) throw new Error("useProject must be used inside ProjectProvider");
  return ctx;
}
