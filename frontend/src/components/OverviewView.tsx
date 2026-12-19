import React from "react";
import {
  Activity,
  AlertCircle,
  Brain,
  CheckCircle2,
  Cpu,
  Layers,
  Plus,
  RefreshCw,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../lib/api";
import { NavPage } from "../types/api";

interface OverviewViewProps {
  onNavigate: (page: NavPage) => void;
}

export const OverviewView: React.FC<OverviewViewProps> = ({ onNavigate }) => {
  const [data, setData] = React.useState<any>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getOverviewAnalytics();
      setData(res);
    } catch (err: any) {
      setError(err?.message || "Failed to load overview analytics");
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  if (loading && !data) {
    return <div className="text-sm text-slate-400 p-8">Loading live workspace telemetry...</div>;
  }

  const stats = data?.stats || {};
  const hindsightOk = data?.hindsight?.connected;
  const bandOk = data?.band?.connected;

  const cards = [
    {
      label: "Active / Investigating",
      value: stats.active_incidents ?? 0,
      icon: AlertCircle,
      accent: "text-amber-400 border-amber-500/30 bg-amber-500/10",
    },
    {
      label: "Resolved Incidents",
      value: stats.resolved_incidents ?? 0,
      icon: CheckCircle2,
      accent: "text-emerald-400 border-emerald-500/30 bg-emerald-500/10",
    },
    {
      label: "Retained in Hindsight",
      value: stats.historical_remembered ?? 0,
      icon: Brain,
      accent: "text-violet-400 border-violet-500/30 bg-violet-500/10",
    },
    {
      label: "Recurring Patterns",
      value: stats.recurring_patterns ?? 0,
      icon: Layers,
      accent: "text-sky-400 border-sky-500/30 bg-sky-500/10",
    },
    {
      label: "Band AI Agents",
      value: `${data?.band?.agents_online_count ?? 0} / ${stats.ai_agents_count ?? 5}`,
      icon: Cpu,
      accent: "text-fuchsia-400 border-fuchsia-500/30 bg-fuchsia-500/10",
    },
    {
      label: "Hindsight Bank",
      value: hindsightOk ? "Online" : "Offline",
      icon: Activity,
      accent: hindsightOk
        ? "text-emerald-300 border-emerald-500/40 bg-emerald-500/10"
        : "text-amber-300 border-amber-500/40 bg-amber-500/10",
    },
  ];

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white tracking-tight">
            {data?.org_name || "OpsRecall"} — Incident Intelligence Overview
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Live metrics computed from PostgreSQL records and Hindsight bank{" "}
            <code className="text-violet-300">{data?.hindsight_bank_id}</code>.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={load}
            className="px-3 py-2 rounded-xl border border-slate-700 bg-slate-900/80 hover:bg-slate-800 text-xs font-medium text-slate-200 flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
          <button
            onClick={() => onNavigate("incidents")}
            className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white flex items-center gap-1.5 shadow-[0_0_20px_rgba(139,92,246,0.35)]"
          >
            <Plus className="w-4 h-4" />
            Report Incident
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/40 text-sm text-rose-200">
          {error}
        </div>
      )}

      {(!hindsightOk || !bandOk) && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-2">
          <div>
            <strong>Infrastructure Notice:</strong>{" "}
            {!hindsightOk && `Hindsight unavailable (${data?.hindsight?.error || "check HINDSIGHT_BASE_URL"}). `}
            {!bandOk && `Band AI agents offline (${data?.band?.error || "configure BAND_* credentials to run live multi-agent rooms"}).`}
          </div>
          <button
            onClick={() => onNavigate("before-after")}
            className="px-2.5 py-1 rounded-lg bg-amber-500/20 border border-amber-400/40 text-amber-100 hover:bg-amber-500/30"
          >
            Inspect Live Status
          </button>
        </div>
      )}

      {/* Stat Cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <div
              key={c.label}
              className="glass-card border border-slate-800/90 rounded-2xl p-4 flex flex-col justify-between"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-400 font-medium">{c.label}</span>
                <span className={`p-1.5 rounded-lg border ${c.accent}`}>
                  <Icon className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="text-2xl font-bold text-white mt-3">{c.value}</div>
            </div>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="glass-card border border-slate-800/90 rounded-2xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-white">Historical Incident Timeline</h2>
            <span className="text-xs text-slate-400">From database occurred_at</span>
          </div>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data?.incident_trends || []}>
                <defs>
                  <linearGradient id="incTotal" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.45} />
                    <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0.0} />
                  </linearGradient>
                  <linearGradient id="incResolved" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10b981" stopOpacity={0.4} />
                    <stop offset="95%" stopColor="#10b981" stopOpacity={0.0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="period" stroke="#64748b" fontSize={11} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    borderRadius: "10px",
                    fontSize: "12px",
                  }}
                />
                <Area type="monotone" dataKey="total" stroke="#8b5cf6" fill="url(#incTotal)" name="Total" />
                <Area type="monotone" dataKey="resolved" stroke="#10b981" fill="url(#incResolved)" name="Resolved" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="glass-card border border-slate-800/90 rounded-2xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-white">Incidents by Service</h2>
            <span className="text-xs text-slate-400">
              {data?.by_origin?.map((o: any) => `${o.origin}: ${o.count}`).join(" · ")}
            </span>
          </div>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data?.by_service || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="service" stroke="#64748b" fontSize={10} interval={0} angle={-15} textAnchor="end" height={50} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    borderRadius: "10px",
                    fontSize: "12px",
                  }}
                />
                <Bar dataKey="count" fill="#38bdf8" radius={[6, 6, 0, 0]} name="Incidents" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  );
};
