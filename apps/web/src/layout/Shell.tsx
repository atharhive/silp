import * as Dropdown from "@radix-ui/react-dropdown-menu";
import { Check, ChevronDown, LogOut, Monitor, Moon, Search, Sun } from "lucide-react";
import { useCallback, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { Icon, Kbd } from "@/design";
import { cn } from "@/lib/cn";
import { useAuth, useMe } from "@/lib/auth";
import { humanize } from "@/lib/format";
import { useLive } from "@/lib/live";
import { useProject } from "@/lib/project";
import { useClock, useOverview } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import { CommandPalette, usePaletteShortcut } from "./CommandPalette";
import { navFor } from "./nav";

const MENU =
  "z-50 min-w-48 rounded-md bg-surface p-1 shadow-pop";
const MENU_ITEM =
  "flex h-8 cursor-pointer items-center gap-2 rounded-md px-2 text-sm text-fg-2 outline-none data-[highlighted]:bg-surface-2 data-[highlighted]:text-fg";

export function Shell() {
  const me = useMe();
  const [palette, setPalette] = useState(false);
  const simMode = useClock().data?.sim_mode ?? false;
  const waiting = useOverview().data?.approvals_mine.length ?? 0;
  usePaletteShortcut(useCallback(() => setPalette((o) => !o), []));
  return (
    <div className="grid min-h-screen grid-cols-[3.5rem_minmax(0,1fr)] lg:grid-cols-[15rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-pop"
      >
        Skip to content
      </a>
      <aside className="sticky top-0 flex h-screen flex-col border-r border-line bg-surface">
        <div className="flex h-12 items-center gap-2 border-b border-line px-4">
          <span aria-hidden className="size-2 bg-accent" />
          <span className="hidden text-base font-medium text-fg lg:inline">Silp</span>
          <span
            className="ml-auto hidden items-center rounded-md border border-line px-1.5 py-0.5 text-xs text-fg-2 lg:inline-flex"
            title="Your role"
          >
            {humanize(me.role)}
          </span>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto p-2 scroll-quiet">
          {navFor(me.role, simMode).map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              title={n.label}
              className={({ isActive }) =>
                cn(
                  "flex h-8 items-center gap-2.5 rounded-md px-2.5 text-sm",
                  isActive ? "bg-surface-2 text-fg" : "text-fg-2 hover:bg-surface-2 hover:text-fg",
                )
              }
            >
              <Icon as={n.icon} />
              <span className="hidden lg:inline">{n.label}</span>
              {n.to === "/approvals" && waiting > 0 && (
                <span
                  aria-label={`${waiting} waiting for you`}
                  className="num ml-auto hidden h-5 min-w-5 items-center justify-center rounded-md bg-accent px-1 text-xs text-accent-fg lg:inline-flex"
                >
                  {waiting}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="min-w-0">
        <TopBar onSearch={() => setPalette(true)} />
        <main id="main" className="mx-auto w-full max-w-[90rem] px-4 py-6 lg:px-8">
          <Outlet />
        </main>
      </div>
      <CommandPalette open={palette} onOpenChange={setPalette} />
    </div>
  );
}

function TopBar({ onSearch }: { onSearch: () => void }) {
  const { me, signOut } = useAuth();
  const { projects, current, select } = useProject();
  const { choice, set } = useTheme();
  const live = useLive();
  const ThemeIcon = choice === "dark" ? Moon : choice === "light" ? Sun : Monitor;
  return (
    <header className="sticky top-0 z-30 flex h-12 items-center gap-3 border-b border-line bg-surface px-4 lg:px-8">
      <Dropdown.Root>
        <Dropdown.Trigger className="flex h-8 max-w-56 items-center gap-2 rounded-md border border-line-strong px-2.5 text-sm text-fg hover:bg-surface-2">
          <span className="truncate">{current?.name ?? "All projects"}</span>
          <Icon as={ChevronDown} className="shrink-0 text-fg-3" />
        </Dropdown.Trigger>
        <Dropdown.Portal>
          <Dropdown.Content align="start" sideOffset={6} className={MENU}>
            <Dropdown.Item className={MENU_ITEM} onSelect={() => select(null)}>
              All projects {!current && <Icon as={Check} className="ml-auto" />}
            </Dropdown.Item>
            {projects.map((p) => (
              <Dropdown.Item key={p.id} className={MENU_ITEM} onSelect={() => select(p.id)}>
                <span className="truncate">{p.name}</span>
                {current?.id === p.id && <Icon as={Check} className="ml-auto" />}
              </Dropdown.Item>
            ))}
          </Dropdown.Content>
        </Dropdown.Portal>
      </Dropdown.Root>

      <button
        type="button"
        onClick={onSearch}
        className="mx-auto flex h-8 w-full max-w-md items-center gap-2 rounded-md border border-line-strong px-2.5 text-sm text-fg-3 hover:bg-surface-2"
      >
        <Icon as={Search} />
        <span className="hidden md:inline">Search or jump to</span>
        <span className="ml-auto hidden gap-1 md:flex">
          <Kbd>Ctrl</Kbd>
          <Kbd>K</Kbd>
        </span>
      </button>

      <span
        role="status"
        className="hidden items-center gap-1.5 text-xs text-fg-2 md:inline-flex"
        title={live.status === "live" ? "Receiving live updates" : "Reconnecting to the server"}
      >
        <span
          aria-hidden
          className={cn("size-1.5 rounded-full", live.status === "live" ? "bg-accent" : "bg-fg-3")}
        />
        {live.status === "live" ? "Live" : live.status === "connecting" ? "Connecting" : "Offline"}
      </span>

      <Dropdown.Root>
        <Dropdown.Trigger
          aria-label="Theme"
          className="flex size-8 items-center justify-center rounded-md text-fg-2 hover:bg-surface-2 hover:text-fg"
        >
          <Icon as={ThemeIcon} />
        </Dropdown.Trigger>
        <Dropdown.Portal>
          <Dropdown.Content align="end" sideOffset={6} className={MENU}>
            {(
              [
                ["system", "System", Monitor],
                ["light", "Light", Sun],
                ["dark", "Dark", Moon],
              ] as const
            ).map(([value, label, glyph]) => (
              <Dropdown.Item key={value} className={MENU_ITEM} onSelect={() => set(value)}>
                <Icon as={glyph} /> {label}
                {choice === value && <Icon as={Check} className="ml-auto" />}
              </Dropdown.Item>
            ))}
          </Dropdown.Content>
        </Dropdown.Portal>
      </Dropdown.Root>

      <Dropdown.Root>
        <Dropdown.Trigger className="flex h-8 items-center gap-2 rounded-md px-2 text-sm text-fg hover:bg-surface-2">
          <span className="hidden max-w-32 truncate md:inline">{me?.name}</span>
          <Icon as={ChevronDown} className="text-fg-3" />
        </Dropdown.Trigger>
        <Dropdown.Portal>
          <Dropdown.Content align="end" sideOffset={6} className={MENU}>
            <div className="px-2 py-1.5">
              <p className="text-sm text-fg">{me?.name}</p>
              <p className="text-xs text-fg-3">{me ? humanize(me.role) : ""}</p>
            </div>
            <Dropdown.Separator className="my-1 h-px bg-line" />
            <Dropdown.Item className={MENU_ITEM} onSelect={signOut}>
              <Icon as={LogOut} /> Sign out
            </Dropdown.Item>
          </Dropdown.Content>
        </Dropdown.Portal>
      </Dropdown.Root>
    </header>
  );
}
