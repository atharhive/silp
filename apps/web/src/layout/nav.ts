import { Briefcase, Lightbulb, Clock, Coins, FileText, LayoutDashboard, ScrollText, ShieldCheck, Users, type LucideIcon } from "lucide-react";
import type { Role } from "@/lib/types";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Roles that see the item. Everyone when omitted. */
  roles?: Role[];
  end?: boolean;
  /** Shown only while the server runs in simulation mode. */
  simOnly?: boolean;
}

/** The sidebar, in order. Pages append themselves here as they land. */
export const NAV: NavItem[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/jobs", label: "Jobs", icon: Briefcase },
  { to: "/approvals", label: "Approvals", icon: ShieldCheck },
  { to: "/files", label: "Files", icon: FileText },
  { to: "/inventions", label: "Inventions", icon: Lightbulb },
  { to: "/audit", label: "Audit log", icon: ScrollText },
  { to: "/team", label: "Team and roles", icon: Users, roles: ["admin"] },
  { to: "/costs", label: "Costs", icon: Coins },
  { to: "/time", label: "Time machine", icon: Clock, simOnly: true },
];

export const navFor = (role: Role, simMode = false): NavItem[] =>
  NAV.filter((n) => (!n.roles || n.roles.includes(role)) && (!n.simOnly || simMode));
