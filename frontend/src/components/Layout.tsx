import { Film, LayoutDashboard, LogOut, Monitor, Radio, Settings, ShieldCheck } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";

const LINKS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/devices", label: "Devices", icon: Monitor },
  { to: "/sessions", label: "Live Sessions", icon: Radio },
  { to: "/recordings", label: "Recordings", icon: Film },
  { to: "/settings", label: "Settings", icon: Settings },
  { to: "/security", label: "Security", icon: ShieldCheck },
];

export function Layout() {
  const { user, logout } = useAuth();
  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <aside className="border-b border-slate-200 bg-white md:w-56 md:shrink-0 md:border-r md:border-b-0">
        <p className="hidden px-5 py-5 font-semibold md:block">Remote Desktop</p>
        <nav className="flex flex-wrap gap-1 p-2 md:flex-col">
          {LINKS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm ${
                  isActive ? "bg-blue-50 font-medium text-accent" : "hover:bg-slate-50"
                }`
              }
            >
              <Icon size={18} aria-hidden />
              {label}
            </NavLink>
          ))}
          <button className="flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm hover:bg-slate-50" onClick={logout}>
            <LogOut size={18} aria-hidden />
            Sign out
          </button>
        </nav>
        <p className="hidden truncate px-5 py-3 text-xs text-slate-500 md:block">{user?.email}</p>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-8">
        <Outlet />
      </main>
    </div>
  );
}
