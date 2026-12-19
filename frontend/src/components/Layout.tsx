import React from "react";
import {
  Activity,
  AlertTriangle,
  Bell,
  Bot,
  Brain,
  Cpu,
  FileSearch,
  GitCompare,
  LayoutDashboard,
  MessageSquareCode,
  RefreshCw,
  Search,
  Settings,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import { HealthStatus, NavPage, UserProfile } from "../types/api";

interface LayoutProps {
  activePage: NavPage;
  onNavigate: (page: NavPage) => void;
  user: UserProfile | null;
  health: HealthStatus | null;
  activeRoomId?: string | null;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  notifications: string[];
  onClearNotifications: () => void;
  onOpenSettings: () => void;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: NavPage; label: string; icon: React.FC<{ className?: string }>; badge?: string }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "incidents", label: "Incident Center", icon: AlertTriangle },
  { id: "agent-room", label: "AI Agent Room", icon: Cpu, badge: "5" },
  { id: "memory", label: "Memory Explorer", icon: Brain },
  { id: "rca", label: "Root Cause Analysis", icon: FileSearch },
  { id: "deployment-risk", label: "Deployment Risk", icon: ShieldAlert },
  { id: "learning", label: "Learning Analytics", icon: TrendingUp },
  { id: "before-after", label: "Memory Impact", icon: GitCompare },
  { id: "copilot", label: "Incident Copilot", icon: MessageSquareCode },
];

export const Layout: React.FC<LayoutProps> = ({
  activePage,
  onNavigate,
  user,
  health,
  activeRoomId,
  searchQuery,
  onSearchChange,
  notifications,
  onClearNotifications,
  onOpenSettings,
  children,
}) => {
  const [showNotifs, setShowNotifs] = React.useState(false);

  return (
    <div className="min-h-screen flex flex-col bg-[#070b14] text-slate-100">
      <div className="flex flex-1 overflow-hidden">
        {/* Left Navigation Rail */}
        <aside className="w-64 shrink-0 border-r border-slate-800/80 bg-[#090e1a]/95 flex flex-col">
          <div className="px-5 py-4 border-b border-slate-800/80 flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-violet-500/30 to-emerald-500/20 border border-violet-500/50 flex items-center justify-center shadow-[0_0_18px_rgba(139,92,246,0.3)]">
              <Bot className="w-5 h-5 text-violet-300" />
            </div>
            <div>
              <div className="font-bold tracking-tight text-white text-base">OpsRecall</div>
              <div className="text-[11px] text-slate-400">Self-Learning Commander</div>
            </div>
          </div>

          <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activePage === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => onNavigate(item.id)}
                  className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition-all ${
                    isActive
                      ? "bg-violet-500/15 text-violet-200 border border-violet-500/40 shadow-[0_0_16px_rgba(139,92,246,0.18)]"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/50 border border-transparent"
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className={`w-4 h-4 ${isActive ? "text-violet-400" : "text-slate-500"}`} />
                    {item.label}
                  </span>
                  {item.badge && (
                    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="p-3 border-t border-slate-800/80">
            <button
              onClick={onOpenSettings}
              className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-sm text-slate-400 hover:text-white hover:bg-slate-800/60 transition"
            >
              <Settings className="w-4 h-4" />
              Settings & Demo Reset
            </button>
          </div>
        </aside>

        {/* Main Workspace */}
        <div className="flex-1 flex flex-col min-w-0">
          {/* Top Bar */}
          <header className="h-14 border-b border-slate-800/80 bg-[#090e1a]/90 px-6 flex items-center justify-between gap-4 shrink-0">
            <div className="relative flex-1 max-w-md">
              <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && searchQuery.trim()) {
                    onNavigate("incidents");
                  }
                }}
                placeholder="Search incidents, INC codes, services, or memories..."
                className="w-full bg-slate-900/90 border border-slate-700/70 rounded-lg pl-9 pr-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-violet-500/60"
              />
            </div>

            <div className="flex items-center gap-3">
              <div className="relative">
                <button
                  onClick={() => setShowNotifs(!showNotifs)}
                  className="relative p-2 rounded-lg border border-slate-800 bg-slate-900/70 hover:bg-slate-800 text-slate-300"
                  title="Learning Notifications"
                >
                  <Bell className="w-4 h-4" />
                  {notifications.length > 0 && (
                    <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-emerald-500 text-[10px] font-bold text-slate-950 flex items-center justify-center">
                      {notifications.length}
                    </span>
                  )}
                </button>
                {showNotifs && (
                  <div className="absolute right-0 mt-2 w-96 bg-slate-900 border border-slate-700 rounded-xl shadow-2xl p-3 z-50">
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                        Learning Notifications
                      </span>
                      {notifications.length > 0 && (
                        <button
                          onClick={onClearNotifications}
                          className="text-xs text-violet-400 hover:underline"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                    {notifications.length === 0 ? (
                      <div className="text-xs text-slate-500 py-3">
                        No new notifications yet. Confirm a resolution or submit a novel incident to observe live Hindsight retention.
                      </div>
                    ) : (
                      <div className="space-y-2 max-h-64 overflow-y-auto">
                        {notifications.map((n, idx) => (
                          <div
                            key={idx}
                            className="text-xs p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-200"
                          >
                            {n}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2.5 pl-3 border-l border-slate-800">
                <div className="h-8 w-8 rounded-full bg-violet-500/20 border border-violet-400/50 flex items-center justify-center text-xs font-bold text-violet-200">
                  {user?.name?.slice(0, 2).toUpperCase() || "ML"}
                </div>
                <div className="hidden sm:block text-left">
                  <div className="text-xs font-semibold text-white leading-tight">
                    {user?.name || "Demo Engineer"}
                  </div>
                  <div className="text-[11px] text-slate-400 leading-tight">
                    {user?.org_name || "AcmeCloud Technologies"}
                  </div>
                </div>
              </div>
            </div>
          </header>

          {/* Main Content */}
          <main className="flex-1 overflow-y-auto circuit-grid-bg p-6">
            {children}
          </main>

          {/* Bottom Infrastructure Status Bar */}
          <footer className="min-h-9 border-t border-slate-800/80 bg-[#080c17] px-6 py-1.5 flex flex-wrap items-center justify-between gap-x-5 gap-y-1 text-[11px] text-slate-400 shrink-0">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
              <span className="flex items-center gap-1.5 whitespace-nowrap">
                <span
                  className={`h-2 w-2 rounded-full shrink-0 ${
                    health?.hindsight?.connected ? "bg-emerald-400 shadow-[0_0_8px_#34d399]" : "bg-amber-400"
                  }`}
                />
                Hindsight:{" "}
                <strong className={health?.hindsight?.connected ? "text-emerald-300" : "text-amber-300"}>
                  {health?.hindsight?.connected ? "Connected" : "Offline"}
                </strong>{" "}
                <span className="text-slate-500">({user?.hindsight_bank_id || "acme-engineering"})</span>
              </span>

              <span className="flex items-center gap-1.5 whitespace-nowrap">
                <span
                  className={`h-2 w-2 rounded-full shrink-0 ${
                    health?.band?.connected ? "bg-violet-400 shadow-[0_0_8px_#a78bfa]" : "bg-amber-400"
                  }`}
                />
                Band AI:{" "}
                <strong className={health?.band?.connected ? "text-violet-300" : "text-amber-300"}>
                  {health?.band?.connected
                    ? `Connected (${health.band.agents_online_count}/5 agents)`
                    : `Agents ${health?.band?.agents_online_count ?? 0}/5`}
                </strong>
                {activeRoomId && <span className="text-slate-500">· Room {activeRoomId.slice(0, 12)}</span>}
              </span>

              <span className="flex items-center gap-1.5 whitespace-nowrap">
                <Activity className="w-3 h-3 text-sky-400 shrink-0" />
                LLM:{" "}
                <span className={health?.llm?.configured ? "text-emerald-300" : "text-amber-300"}>
                  {health?.llm?.configured ? `${health.llm.provider}/${health.llm.model}` : "Key not set"}
                </span>
              </span>
            </div>

            <div className="text-slate-500 whitespace-nowrap">
              Your engineering team&apos;s memory never goes offline.
            </div>
          </footer>
        </div>
      </div>
    </div>
  );
};
