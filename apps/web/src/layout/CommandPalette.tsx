import * as RadixDialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { Command } from "cmdk";
import { Briefcase, FolderKanban, LogOut, Moon, Search } from "lucide-react";
import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Icon } from "@/design";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { shortId } from "@/lib/format";
import { useProject } from "@/lib/project";
import { useTheme } from "@/lib/theme";
import type { JobSummary } from "@/lib/types";
import { navFor } from "./nav";

const ITEM =
  "flex h-8 cursor-pointer items-center gap-2 rounded-md px-2 text-sm text-fg-2 aria-selected:bg-surface-2 aria-selected:text-fg";

/** Jump anywhere, switch project, find a job, change theme. Opens with Ctrl or ⌘ K. */
export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const { me, signOut } = useAuth();
  const { projects, select } = useProject();
  const { cycle } = useTheme();
  const jobs = useQuery({
    queryKey: ["jobs", "recent"],
    queryFn: () => api.get<JobSummary[]>("/jobs?limit=30"),
    enabled: open,
  });
  const go = (to: string) => () => {
    onOpenChange(false);
    navigate(to);
  };
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-40 bg-overlay" />
        <RadixDialog.Content
          aria-label="Command palette"
          className="fixed top-[14vh] left-1/2 z-50 w-[36rem] max-w-[92vw] -translate-x-1/2 overflow-hidden rounded-md bg-surface shadow-pop"
        >
          <RadixDialog.Title className="sr-only">Command palette</RadixDialog.Title>
          <RadixDialog.Description className="sr-only">Search pages, projects and jobs</RadixDialog.Description>
          <Command label="Command palette">
            <div className="flex items-center gap-2 border-b border-line px-3">
              <Icon as={Search} className="text-fg-3" />
              <Command.Input
                autoFocus
                placeholder="Search pages, projects and jobs"
                className="h-11 w-full bg-transparent text-sm text-fg outline-none placeholder:text-fg-3"
              />
            </div>
            <Command.List className="scroll-quiet max-h-80 overflow-auto p-1.5">
              <Command.Empty className="px-2 py-6 text-sm text-fg-2">Nothing matches that.</Command.Empty>
              <Command.Group heading="Go to" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:text-fg-3">
                {me &&
                  navFor(me.role).map((n) => (
                    <Command.Item key={n.to} value={`go ${n.label}`} onSelect={go(n.to)} className={ITEM}>
                      <Icon as={n.icon} /> {n.label}
                    </Command.Item>
                  ))}
              </Command.Group>
              {projects.length > 0 && (
                <Command.Group heading="Project" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:text-fg-3">
                  {projects.map((p) => (
                    <Command.Item
                      key={p.id}
                      value={`project ${p.name} ${p.location}`}
                      onSelect={() => (select(p.id), onOpenChange(false))}
                      className={ITEM}
                    >
                      <Icon as={FolderKanban} /> {p.name}
                      <span className="ml-auto text-xs text-fg-3">{p.location}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              )}
              {jobs.data && jobs.data.length > 0 && (
                <Command.Group heading="Jobs" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:text-fg-3">
                  {jobs.data.map((j) => (
                    <Command.Item
                      key={j.id}
                      value={`job ${shortId(j.id)} ${j.text}`}
                      onSelect={go(`/jobs/${j.id}`)}
                      className={ITEM}
                    >
                      <Icon as={Briefcase} />
                      <span className="truncate">{j.text}</span>
                      <span className="num ml-auto text-xs text-fg-3">{shortId(j.id)}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              )}
              <Command.Group heading="Actions" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:text-fg-3">
                <Command.Item value="change theme" onSelect={() => (cycle(), onOpenChange(false))} className={ITEM}>
                  <Icon as={Moon} /> Change theme
                </Command.Item>
                <Command.Item value="sign out" onSelect={() => (onOpenChange(false), signOut())} className={ITEM}>
                  <Icon as={LogOut} /> Sign out
                </Command.Item>
              </Command.Group>
            </Command.List>
          </Command>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export function usePaletteShortcut(toggle: () => void): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle]);
}
