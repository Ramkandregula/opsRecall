import React from "react";
import { TrendingUp } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../lib/api";

export const LearningAnalyticsView: React.FC = () => {
  const [data, setData] = React.useState<any>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    api
      .getLearningAnalytics()
      .then(setData)
      .catch((err) => setError(err?.message || "Failed to load learning analytics"));
  }, []);

  if (error) {
    return <div className="p-4 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">{error}</div>;
  }
  if (!data) {
    return <div className="text-sm text-slate-400 p-8">Loading organizational learning analytics...</div>;
  }

  const ops = data.memory_operations || {};

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2.5">
          <TrendingUp className="w-6 h-6 text-emerald-400" />
          Learning Analytics
        </h1>
        <p className="text-sm text-slate-400 mt-1">
          Real telemetry from <code>memory_log</code>, incident outcomes, engineer feedback, and discovered patterns.
        </p>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
        {[
          ["Hindsight Retains", ops.retain ?? 0],
          ["Hindsight Recalls", ops.recall ?? 0],
          ["Hindsight Reflects", ops.reflect ?? 0],
          ["Fix Success Rate", `${data.fix_success_rate_pct ?? 0}%`],
          ["Patterns Discovered", data.patterns_discovered ?? 0],
        ].map(([label, val]) => (
          <div key={String(label)} className="glass-card border border-slate-800/90 rounded-2xl p-4">
            <div className="text-xs text-slate-400">{label}</div>
            <div className="text-2xl font-bold text-white mt-2">{val}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="glass-card border border-slate-800/90 rounded-2xl p-5">
          <h2 className="text-sm font-semibold text-white mb-4">Memories Retained & Recalled Over Time</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data.memory_growth_series || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="date" stroke="#64748b" fontSize={11} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: "12px" }} />
                <Line type="monotone" dataKey="cumulative_retained" stroke="#10b981" strokeWidth={2} name="Cumulative Retained" />
                <Line type="monotone" dataKey="recalls" stroke="#8b5cf6" strokeWidth={2} name="Recalls" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="glass-card border border-slate-800/90 rounded-2xl p-5">
          <h2 className="text-sm font-semibold text-white mb-4">Top Recurring Pattern Categories</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.repeat_pattern_series || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="pattern" stroke="#64748b" fontSize={10} interval={0} angle={-15} textAnchor="end" height={50} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: "12px" }} />
                <Bar dataKey="incidents" fill="#a855f7" radius={[6, 6, 0, 0]} name="Incidents" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Audit Log */}
      <div className="glass-card border border-slate-800/90 rounded-2xl p-5 space-y-3">
        <h2 className="text-sm font-semibold text-white">Recent Hindsight Memory Audit Log</h2>
        <div className="space-y-2 max-h-72 overflow-y-auto">
          {(data.recent_memory_logs || []).map((log: any) => (
            <div key={log.id} className="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800 flex items-center justify-between text-xs gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <span className="px-2 py-0.5 rounded font-mono text-[10px] bg-emerald-500/15 border border-emerald-500/35 text-emerald-300">
                  {log.action}
                </span>
                <span className="text-slate-200 truncate">{log.summary}</span>
              </div>
              <span className="text-[11px] font-mono text-slate-400 shrink-0">results: {log.result_count}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
