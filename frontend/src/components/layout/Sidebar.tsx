import { NavLink } from "react-router-dom";
import { motion } from "framer-motion";
import {
  Activity,
  BellRing,
  BookOpen,
  BrainCircuit,
  Briefcase,
  CalendarDays,
  Landmark,
  LayoutDashboard,
  LineChart,
  LogOut,
  Newspaper,
  Plus,
  Settings2,
} from "lucide-react";
import { Logo } from "@/components/Logo";
import { useAlerts } from "@/api/queries";
import { useAuth } from "@/store/auth";
import { useUi } from "@/store/ui";
import { cn } from "@/lib/utils";

export const NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/markets", label: "Markets", icon: LineChart },
  { to: "/macro", label: "Macro", icon: Landmark },
  { to: "/news", label: "News", icon: Newspaper },
  { to: "/alerts", label: "Alerts", icon: BellRing },
  { to: "/models", label: "Models", icon: BrainCircuit },
  { to: "/simulator", label: "Simulator", icon: Activity },
  { to: "/guides", label: "Guides", icon: BookOpen },
  { to: "/portfolio", label: "Portfolio", icon: Briefcase },
  { to: "/calendar", label: "Calendar", icon: CalendarDays },
  { to: "/settings", label: "Settings", icon: Settings2 },
];

export function Sidebar() {
  const { data } = useAlerts(60);
  const unread = data?.unread ?? 0;
  const user = useAuth((s) => s.user);
  const clear = useAuth((s) => s.clear);
  const openAdd = useUi((s) => s.openAdd);

  const initials = (user?.display_name || user?.email || "A")
    .split(/\s|@/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join("");

  return (
    <aside className="sticky top-0 hidden h-screen w-[236px] shrink-0 flex-col border-r border-white/[0.06] bg-ink-950/60 px-4 py-5 backdrop-blur-xl lg:flex">
      <Logo className="px-2" />

      <button
        onClick={() => openAdd()}
        className="btn mt-7 w-full border border-mint-400/25 bg-mint-400/10 py-2.5 text-mint-300 transition hover:border-mint-400/50 hover:bg-mint-400/15"
      >
        <Plus className="h-4 w-4" />
        Add ticker
      </button>

      <nav className="mt-6 flex flex-1 flex-col gap-1">
        {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cn(
                "group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition",
                isActive
                  ? "text-mist-100"
                  : "text-mist-400 hover:bg-white/[0.03] hover:text-mist-200",
              )
            }
          >
            {({ isActive }) => (
              <>
                {isActive && (
                  <motion.span
                    layoutId="nav-active"
                    className="absolute inset-0 rounded-xl border border-white/[0.07] bg-white/[0.05]"
                    transition={{ type: "spring", stiffness: 380, damping: 32 }}
                  />
                )}
                <Icon
                  className={cn(
                    "relative h-[18px] w-[18px]",
                    isActive ? "text-mint-400" : "text-mist-500 group-hover:text-mist-300",
                  )}
                />
                <span className="relative">{label}</span>
                {label === "Alerts" && unread > 0 && (
                  <span className="relative ml-auto rounded-full bg-rose-400/15 px-2 py-0.5 text-[10px] font-semibold text-rose-400">
                    {unread > 99 ? "99+" : unread}
                  </span>
                )}
              </>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="mt-4 rounded-2xl border border-white/[0.06] bg-white/[0.02] p-3">
        <div className="flex items-center gap-2.5">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-gradient-to-br from-mint-400/25 to-sky-400/20 text-[11px] font-semibold text-mint-300">
            {initials || "A"}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-mist-200">
              {user?.display_name || "Analyst"}
            </div>
            <div className="truncate text-[10px] text-mist-500">{user?.email}</div>
          </div>
          <button
            onClick={() => {
              fetch("/api/auth/logout", { method: "POST", credentials: "include" }).catch(() => {});
              clear();
            }}
            className="text-mist-500 transition hover:text-rose-400"
            title="Sign out"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between px-1 text-[10px] text-mist-500">
        <span>v0.1.0 · local</span>
        <span className="flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 rounded-full bg-mint-400 shadow-[0_0_8px_#5EF2C0]" />
          live
        </span>
      </div>
    </aside>
  );
}

export function MobileNav() {
  const openAdd = useUi((s) => s.openAdd);
  const { data } = useAlerts(60);
  const unread = data?.unread ?? 0;
  return (
    <nav className="fixed inset-x-0 bottom-0 z-40 border-t border-white/[0.08] bg-ink-950/95 backdrop-blur-xl lg:hidden">
      {/* Primary 4-item row + Add button */}
      <div className="flex items-center justify-around px-1 py-1.5">
        {NAV_ITEMS.slice(0, 4).map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cn(
                "flex flex-col items-center gap-0.5 rounded-lg px-3 py-1 text-[9px]",
                isActive ? "text-mint-400" : "text-mist-500",
              )
            }
          >
            {({ isActive }) => (
              <>
                <span className="relative">
                  <Icon className="h-[18px] w-[18px]" />
                  {label === "Alerts" && unread > 0 && (
                    <span className="absolute -right-1.5 -top-1 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-rose-500 text-[7px] font-bold text-white">
                      {unread > 9 ? "9+" : unread}
                    </span>
                  )}
                </span>
                <span className={isActive ? "text-mint-400" : ""}>{label}</span>
              </>
            )}
          </NavLink>
        ))}
        <button
          onClick={() => openAdd()}
          className="flex flex-col items-center gap-0.5 rounded-lg px-3 py-1 text-[9px] text-mint-400"
        >
          <Plus className="h-[18px] w-[18px]" />
          Add
        </button>
      </div>
      {/* Secondary row — Models, Guides, Portfolio, Calendar, Settings */}
      <div className="flex items-center justify-center gap-0.5 border-t border-white/[0.05] px-2 pb-1 pt-0.5">
        {NAV_ITEMS.slice(4).map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-1 rounded-lg px-2.5 py-0.5 text-[8.5px]",
                isActive ? "text-mint-400" : "text-mist-500",
              )
            }
          >
            <Icon className="h-3 w-3" />
            {label}
          </NavLink>
        ))}
      </div>
    </nav>
  );
}
