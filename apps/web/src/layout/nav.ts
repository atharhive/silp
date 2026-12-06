import { Briefcase, FileText, LayoutDashboard, ScrollText, ShieldCheck, Users, type LucideIcon } from "lucide-react";
import type { Role } from "@/lib/types";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Roles that see the item. Everyone when omitted. */
  roles?: Role[];
  end?: boolean;
}

/** The sidebar, in order. Pages append themselves here as they land. */
export const NAV: NavItem[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/jobs", label: "Jobs", icon: Briefcase },
  { to: "/approvals", label: "Approvals", icon: ShieldCheck },
  { to: "/files", label: "Files", icon: FileText },
  { to: "/audit", label: "Audit log", icon: ScrollText },
  { to: "/team", label: "Team and roles", icon: Users, roles: ["admin"] },
];

export const navFor = (role: Role): NavItem[] => NAV.filter((n) => !n.roles || n.roles.includes(role));
