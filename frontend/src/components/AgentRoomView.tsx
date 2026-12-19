import React from "react";
import { motion } from "framer-motion";
import {
  Activity,
  ArrowRight,
  Brain,
  CheckCircle2,
  Copy,
  FileText,
  MoreHorizontal,
  ShieldCheck,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";
import {
  Bar,
  BarChart,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, subscribeInvestigationEvents } from "../lib/api";
import { AgentEventItem, InvestigationDetail } from "../types/api";

interface AgentRoomViewProps {
  investigationId: string | null;
  onOpenRca: (incidentId: string, investigationId: string) => void;
  onRunSimilarScenario: (diagnosis: Record<string, any>) => void;
  onLearningNotice: (message: string) => void;
}

const AGENT_META = {
  incident_commander: {
    title: "INCIDENT COMMANDER",
    accent: "purple",
    border: "border-violet-500/50 shadow-[0_0_28px_rgba(168,85,247,0.22)]",
    text: "text-violet-300",
    bar: "bg-violet-500",
    icon: Sparkles,
  },
  memory_investigator: {
    title: "MEMORY INVESTIGATOR",
    accent: "green",
    border: "border-emerald-500/50 shadow-[0_0_24px_rgba(16,185,129,0.2)]",
    text: "text-emerald-300",
    bar: "bg-emerald-500",
    icon: Brain,
  },
  log_analyst: {
    title: "LOG ANALYST",
    accent: "yellow",
    border: "border-amber-400/50 shadow-[0_0_24px_rgba(234,179,8,0.18)]",
    text: "text-amber-300",
    bar: "bg-amber-400",
    icon: Terminal,
  },
  resolution_strategist: {
    title: "RESOLUTION STRATEGIST",
    accent: "blue",
    border: "border-sky-500/50 shadow-[0_0_24px_rgba(56,189,248,0.2)]",
    text: "text-sky-300",
    bar: "bg-sky-500",
    icon: FileText,
  },
  safety_critic: {
    title: "SAFETY & CRITIC",
    accent: "orange",
    border: "border-orange-500/50 shadow-[0_0_24px_rgba(249,115,22,0.2)]",
    text: "text-orange-300",
    bar: "bg-orange-500",
    icon: ShieldCheck,
  },
};

export const AgentRoomView: React.FC<AgentRoomViewProps> = ({
  investigationId,
  onOpenRca,
  onRunSimilarScenario,
  onLearningNotice,
}) => {
  const [inv, setInv] = React.useState<InvestigationDetail | null>(null);
  const [events, setEvents] = React.useState<AgentEventItem[]>([]);
  const [selectedHandoff, setSelectedHandoff] = React.useState<AgentEventItem | null>(null);
  const [streamError, setStreamError] = React.useState<string | null>(null);
  const notifiedNoMatchRef = React.useRef<string | null>(null);

  const loadSnapshot = React.useCallback(async () => {
    if (!investigationId) return;
    try {
      const detail = await api.getInvestigation(investigationId);
      setInv(detail);
      setEvents(detail.agent_events || []);
    } catch (err: any) {
      setStreamError(err?.message || "Failed to load investigation");
    }
  }, [investigationId]);

  React.useEffect(() => {
    if (!investigationId) return;
    setEvents([]);
    setStreamError(null);
    loadSnapshot();

    const unsubscribe = subscribeInvestigationEvents(
      investigationId,
      (evt: AgentEventItem) => {
        setEvents((prev) => (prev.some((x) => x.id === evt.id) ? prev : [...prev, evt]));
        if (evt.event_type === "task_complete" || evt.event_type === "error") {
          loadSnapshot();
        }
      },
      () => {
        loadSnapshot();
      },
      () => {
        loadSnapshot();
      }
    );
    return unsubscribe;
  }, [investigationId, loadSnapshot]);

  React.useEffect(() => {
    if (
      inv &&
      inv.match_outcome === "none" &&
      inv.final_diagnosis?.new_memory_added &&
      notifiedNoMatchRef.current !== inv.id
    ) {
      notifiedNoMatchRef.current = inv.id;
      onLearningNotice(
        `New incident ${inv.final_diagnosis.incident_code || ""} had no prior match and was added to Hindsight organizational memory.`
      );
    }
  }, [inv, onLearningNotice]);

  if (!investigationId) {
    return (
      <div className="max-w-4xl mx-auto glass-card border border-slate-800 rounded-2xl p-10 text-center space-y-3">
        <Activity className="w-10 h-10 text-violet-400 mx-auto" />
        <h2 className="text-xl font-bold text-white">AI Agent Room — Band Orchestra</h2>
        <p className="text-sm text-slate-400">
          Select an incident in <strong>Incident Center</strong> and click <strong>Investigate</strong> to open a live
          Band room and watch all 5 agents collaborate in real time.
        </p>
      </div>
    );
  }

  // Derive per-agent state strictly from real persisted Band events
  const getAgentState = (role: string) => {
    const mine = events.filter((e) => e.from_agent === role);
    const latest = mine[mine.length - 1];
    return {
      status: latest?.payload?.card_status || "Idle",
      progress: typeof latest?.payload?.progress === "number" ? latest.payload.progress : 0,
      taskLabel: latest?.payload?.task_label || "WAITING FOR HANDOFF",
      latestPayload: latest?.payload || {},
      allPayloads: mine.map((m) => m.payload),
    };
  };

  const cmd = getAgentState("incident_commander");
  const mem = getAgentState("memory_investigator");
  const log = getAgentState("log_analyst");
  const strat = getAgentState("resolution_strategist");
  const crit = getAgentState("safety_critic");

  const handoffBetween = (from: string, to: string) =>
    events.find((e) => e.event_type === "handoff" && e.from_agent === from && e.to_agent === to) || null;

  const hCmdMem = handoffBetween("incident_commander", "memory_investigator");
  const hCmdLog = handoffBetween("incident_commander", "log_analyst");
  const hMemStrat = handoffBetween("memory_investigator", "resolution_strategist");
  const hLogStrat = handoffBetween("log_analyst", "resolution_strategist");
  const hStratCrit = handoffBetween("resolution_strategist", "safety_critic");
  const hCritCmd = handoffBetween("safety_critic", "incident_commander");

  const matchedIncidents =
    events
      .filter((e) => e.from_agent === "memory_investigator" && e.payload?.matched_incidents)
      .slice(-1)[0]?.payload?.matched_incidents || [];

  const memQueries =
    events
      .filter((e) => e.from_agent === "memory_investigator" && e.payload?.queries)
      .slice(-1)[0]?.payload?.queries || [];

  const logAnalysis =
    events
      .filter((e) => e.from_agent === "log_analyst" && e.payload?.log_analysis)
      .slice(-1)[0]?.payload?.log_analysis || {};

  const stratResult =
    events
      .filter((e) => e.from_agent === "resolution_strategist" && e.payload?.draft_text)
      .slice(-1)[0]?.payload || {};

  const critResult =
    events
      .filter((e) => e.from_agent === "safety_critic" && e.payload?.checklist)
      .slice(-1)[0]?.payload || {};

  const diagnosis = inv?.final_diagnosis || cmd.latestPayload?.final_diagnosis;

  const latestError = events
    .filter((e) => e.event_type === "error")
    .slice(-1)[0]?.payload?.content;

  return (
    <div className="space-y-6 max-w-[1480px] mx-auto">
      {streamError && (
        <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">
          {streamError}
        </div>
      )}

      {inv?.status === "failed" && (
        <div className="p-4 rounded-2xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200 space-y-1">
          <div className="font-semibold text-rose-300">Investigation failed</div>
          <div>{inv.confidence_notes || latestError || "Band orchestration did not complete."}</div>
        </div>
      )}

      {/* No Match Notification Banner */}
      {inv?.match_outcome === "none" && (
        <div className="p-4 rounded-2xl bg-emerald-500/10 border border-emerald-500/40 flex flex-wrap items-center justify-between gap-4 shadow-[0_0_24px_rgba(16,185,129,0.15)]">
          <div>
            <div className="text-sm font-semibold text-emerald-300">
              New incident added to organizational memory
            </div>
            <div className="text-xs text-slate-300 mt-0.5">
              No sufficiently similar historical incident was found in Hindsight. {diagnosis?.incident_code} has been
              retained as a new experience (tagged <code className="text-emerald-300">no_prior_match</code>).
            </div>
          </div>
          {diagnosis && (
            <button
              onClick={() => onRunSimilarScenario(diagnosis)}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white flex items-center gap-1.5"
            >
              Run similar incident
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      )}

      {/* Top Orchestrator Card: Incident Commander (Purple) */}
      <motion.div
        initial={{ opacity: 0, y: -8 }}
        animate={{ opacity: 1, y: 0 }}
        className={`glass-card border ${AGENT_META.incident_commander.border} rounded-2xl p-5`}
      >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-violet-500/20 border border-violet-500/50 flex items-center justify-center">
              <Sparkles className="w-5 h-5 text-violet-300" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <span className="text-xs font-bold tracking-wider text-violet-300">
                  {AGENT_META.incident_commander.title}
                </span>
                <span className="text-[11px] px-2 py-0.5 rounded-full bg-violet-500/20 border border-violet-500/40 text-violet-200">
                  {cmd.status}
                </span>
                {inv?.band_room_id && (
                  <span className="text-[11px] font-mono text-slate-400">
                    Band Room: {inv.band_room_id}
                  </span>
                )}
              </div>
              <div className="text-sm font-medium text-white mt-0.5">
                {diagnosis?.title || `Orchestrating Investigation ${inv?.id?.slice(0, 8) || ""}`}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-4">
            {inv?.match_outcome && (
              <div className="text-right">
                <div className="text-[11px] uppercase tracking-wider text-slate-400">Outcome & Confidence</div>
                <div className="flex items-center gap-2 mt-0.5">
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                      inv.match_outcome === "strong"
                        ? "bg-emerald-500/20 border-emerald-500/40 text-emerald-300"
                        : inv.match_outcome === "partial"
                        ? "bg-amber-500/20 border-amber-500/40 text-amber-300"
                        : "bg-slate-700/60 border-slate-500 text-slate-200"
                    }`}
                  >
                    {inv.match_outcome === "strong"
                      ? "Strong Match"
                      : inv.match_outcome === "partial"
                      ? "Partial Match"
                      : "No Match"}
                  </span>
                  <span className="text-xs font-semibold text-white">
                    {inv.confidence_label}
                    {typeof inv.confidence_score === "number" ? ` (${Math.round(inv.confidence_score * 100)}%)` : ""}
                  </span>
                </div>
              </div>
            )}

            {inv?.status === "completed" && (
              <button
                onClick={() => onOpenRca(inv.incident_id, inv.id)}
                className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white flex items-center gap-1.5"
              >
                Open RCA & Confirm Fix
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>

        {/* Commander Progress Bar */}
        <div className="mt-4">
          <div className="flex justify-between text-[11px] font-mono text-slate-400 mb-1">
            <span>{cmd.taskLabel}</span>
            <span className="text-violet-300">{cmd.progress}%</span>
          </div>
          <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
            <div
              className="h-full bg-violet-500 transition-all duration-500"
              style={{ width: `${cmd.progress}%` }}
            />
          </div>
        </div>
      </motion.div>

      {/* Interactive Band Handoff Connectors Strip (clickable real Band handoffs) */}
      <div className="glass-card border border-slate-800/80 rounded-2xl px-4 py-3">
        <div className="text-[11px] uppercase tracking-wider text-slate-400 mb-2 flex items-center justify-between">
          <span>Live Band Handoff Channels (Click any active link to inspect transferred payload)</span>
          <span className="font-mono text-slate-500">5 agents · 1 investigation</span>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
          {[
            { label: "Commander → Memory", evt: hCmdMem, color: "#10b981" },
            { label: "Commander → Logs", evt: hCmdLog, color: "#eab308" },
            { label: "Memory → Strategist", evt: hMemStrat, color: "#38bdf8" },
            { label: "Logs → Strategist", evt: hLogStrat, color: "#38bdf8" },
            { label: "Strategist → Critic", evt: hStratCrit, color: "#f97316" },
            { label: "Critic → Commander", evt: hCritCmd, color: "#a855f7" },
          ].map((conn) => (
            <button
              key={conn.label}
              disabled={!conn.evt}
              onClick={() => conn.evt && setSelectedHandoff(conn.evt)}
              className={`p-2 rounded-xl border text-left transition ${
                conn.evt
                  ? "bg-slate-900/90 border-slate-700 hover:border-violet-400 cursor-pointer"
                  : "bg-slate-950/40 border-slate-800/60 opacity-45 cursor-default"
              }`}
            >
              <div className="text-[11px] font-medium text-slate-200 truncate">{conn.label}</div>
              <svg viewBox="0 0 120 16" className="w-full h-4 mt-1">
                <line
                  x1="4"
                  y1="8"
                  x2="116"
                  y2="8"
                  stroke={conn.evt ? conn.color : "#334155"}
                  strokeWidth="2.5"
                  className={conn.evt ? "animate-flow-line" : ""}
                />
                {conn.evt && <circle cx="112" cy="8" r="3" fill={conn.color} />}
              </svg>
              <div className="text-[10px] font-mono text-slate-400">
                {conn.evt ? `${conn.evt.duration_ms ?? 0}ms · Band OK` : "Pending"}
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* 4 Horizontal Specialist Orchestra Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-5">
        {/* 1. Memory Investigator (Green) */}
        <div className={`glass-card border ${AGENT_META.memory_investigator.border} rounded-2xl p-4 flex flex-col justify-between`}>
          <div>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Brain className="w-4 h-4 text-emerald-400" />
                <span className="text-xs font-bold tracking-wider text-white">
                  {AGENT_META.memory_investigator.title}
                </span>
              </div>
              <span className="text-[11px] font-semibold text-emerald-300">{mem.status}</span>
            </div>

            <div className="mt-3">
              <div className="flex justify-between text-[10px] font-mono text-slate-400 mb-1">
                <span>{mem.taskLabel}</span>
                <span className="text-emerald-300">{mem.progress}%</span>
              </div>
              <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                <div className="h-full bg-emerald-500 transition-all duration-500" style={{ width: `${mem.progress}%` }} />
              </div>
            </div>

            <div className="mt-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between text-slate-300 bg-slate-900/70 rounded-lg px-2.5 py-1.5 border border-slate-800">
                <span>Memories Recalled</span>
                <strong className="text-emerald-300">{mem.latestPayload?.memories_scanned ?? 0}</strong>
              </div>

              {memQueries.length > 0 && (
                <div className="text-[11px] text-slate-400">
                  <span className="text-slate-500">Expanded queries:</span> {memQueries.length}
                </div>
              )}

              <div className="space-y-1.5">
                {matchedIncidents.length === 0 ? (
                  <div className="p-2.5 rounded-xl bg-slate-900/60 border border-slate-800 text-[11px] text-slate-400">
                    {mem.status === "Completed" ? "No similar incident found in Hindsight." : "Awaiting Hindsight recall..."}
                  </div>
                ) : (
                  matchedIncidents.map((m: any) => (
                    <div
                      key={m.incident_code}
                      className="p-2 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-start justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <div className="font-mono font-semibold text-emerald-300 text-[11px]">
                          {m.incident_code} · {m.service}
                        </div>
                        <div className="text-[11px] text-slate-200 line-clamp-2">{m.title}</div>
                        {m.failed_fixes?.length > 0 && (
                          <div className="text-[10px] text-amber-300 mt-0.5 line-clamp-1">
                            Failed fix: {m.failed_fixes[0]}
                          </div>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>

        {/* 2. Log Analyst (Yellow) */}
        <div className={`glass-card border ${AGENT_META.log_analyst.border} rounded-2xl p-4 flex flex-col justify-between`}>
          <div>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Terminal className="w-4 h-4 text-amber-400" />
                <span className="text-xs font-bold tracking-wider text-white">{AGENT_META.log_analyst.title}</span>
              </div>
              <span className="text-[11px] font-semibold text-amber-300">{log.status}</span>
            </div>

            <div className="mt-3">
              <div className="flex justify-between text-[10px] font-mono text-slate-400 mb-1">
                <span>{log.taskLabel}</span>
                <span className="text-amber-300">{log.progress}%</span>
              </div>
              <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                <div className="h-full bg-amber-400 transition-all duration-500" style={{ width: `${log.progress}%` }} />
              </div>
            </div>

            <div className="mt-4 space-y-3">
              <div className="flex flex-wrap gap-1">
                {(logAnalysis.detected_signals || []).map((sig: string) => (
                  <span
                    key={sig}
                    className="px-2 py-0.5 rounded-md bg-amber-500/15 border border-amber-500/35 text-[10px] font-mono text-amber-200"
                  >
                    {sig}
                  </span>
                ))}
              </div>

              <div className="h-24 bg-slate-950/60 rounded-xl p-1.5 border border-slate-800">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={logAnalysis.error_counts_by_type || []}>
                    <XAxis dataKey="type" hide />
                    <YAxis hide />
                    <Tooltip
                      contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: "10px" }}
                    />
                    <Bar dataKey="count" fill="#eab308" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>

              <div className="h-20 bg-slate-950/60 rounded-xl p-1.5 border border-slate-800">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={logAnalysis.error_rate_series || []}>
                    <XAxis dataKey="time" hide />
                    <YAxis hide />
                    <Tooltip
                      contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: "10px" }}
                    />
                    <Line type="monotone" dataKey="errors" stroke="#facc15" strokeWidth={2} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        </div>

        {/* 3. Resolution Strategist (Blue) */}
        <div className={`glass-card border ${AGENT_META.resolution_strategist.border} rounded-2xl p-4 flex flex-col justify-between`}>
          <div>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FileText className="w-4 h-4 text-sky-400" />
                <span className="text-xs font-bold tracking-wider text-white">
                  {AGENT_META.resolution_strategist.title}
                </span>
              </div>
              <span className="text-[11px] font-semibold text-sky-300">{strat.status}</span>
            </div>

            <div className="mt-3">
              <div className="flex justify-between text-[10px] font-mono text-slate-400 mb-1">
                <span>{strat.taskLabel}</span>
                <span className="text-sky-300">{strat.progress}%</span>
              </div>
              <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                <div className="h-full bg-sky-500 transition-all duration-500" style={{ width: `${strat.progress}%` }} />
              </div>
            </div>

            <div className="mt-4 bg-slate-950/80 border border-slate-800 rounded-xl p-3 space-y-2">
              <div className="flex items-center justify-between border-b border-slate-800 pb-1.5">
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 border border-sky-500/40">
                  {stratResult.draft_version || "Draft v1"}
                </span>
                {stratResult.draft_text && (
                  <button
                    onClick={() => navigator.clipboard.writeText(stratResult.draft_text)}
                    className="text-slate-400 hover:text-white"
                    title="Copy draft"
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
              <pre className="text-[11px] font-mono text-slate-300 whitespace-pre-wrap leading-relaxed max-h-52 overflow-y-auto">
                {stratResult.draft_text || "Waiting for Memory Investigator & Log Analyst handoffs..."}
              </pre>
            </div>
          </div>
        </div>

        {/* 4. Safety & Critic (Orange) */}
        <div className={`glass-card border ${AGENT_META.safety_critic.border} rounded-2xl p-4 flex flex-col justify-between`}>
          <div>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-orange-400" />
                <span className="text-xs font-bold tracking-wider text-white">
                  {AGENT_META.safety_critic.title}
                </span>
              </div>
              <span className="text-[11px] font-semibold text-orange-300">{crit.status}</span>
            </div>

            <div className="mt-3">
              <div className="flex justify-between text-[10px] font-mono text-slate-400 mb-1">
                <span>{crit.taskLabel}</span>
                <span className="text-orange-300">{crit.progress}%</span>
              </div>
              <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                <div className="h-full bg-orange-500 transition-all duration-500" style={{ width: `${crit.progress}%` }} />
              </div>
            </div>

            <div className="mt-4 space-y-2 text-xs">
              {[
                ["Evidence Verified", critResult.checklist?.evidence_verified],
                ["Prior Fix Applicable", critResult.checklist?.prior_fix_applicable],
                ["Risky Step Flagged", critResult.checklist?.risky_step_flagged],
                ["Engineer Approval Needed", critResult.checklist?.approval_needed],
              ].map(([label, val]) => (
                <div
                  key={String(label)}
                  className="flex items-center justify-between bg-slate-900/70 border border-slate-800 rounded-lg px-2.5 py-1.5"
                >
                  <span className="text-slate-300 text-[11px]">{label}</span>
                  <span
                    className={`text-[11px] font-semibold ${
                      val === true ? "text-emerald-300" : val === false ? "text-amber-300" : "text-slate-500"
                    }`}
                  >
                    {val === true ? "Yes" : val === false ? "No" : "—"}
                  </span>
                </div>
              ))}

              {critResult.decision_chip && (
                <div className="pt-2 flex items-center gap-2">
                  <span
                    className={`px-3 py-1 rounded-full text-xs font-semibold border ${
                      critResult.decision_chip === "Approved"
                        ? "bg-emerald-500/20 border-emerald-500/40 text-emerald-300"
                        : "bg-orange-500/20 border-orange-500/40 text-orange-300"
                    }`}
                  >
                    {critResult.decision_chip}
                  </span>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Real Band Agent Collaboration Trace Table */}
      <div className="glass-card border border-slate-800/90 rounded-2xl p-5">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-white">
            Band Collaboration Execution Trace ({events.length} persisted Band events)
          </h3>
          <span className="text-xs font-mono text-slate-400">
            Room: {inv?.band_room_id || "—"}
          </span>
        </div>

        <div className="space-y-2 max-h-80 overflow-y-auto">
          {events.map((evt) => (
            <div
              key={evt.id}
              className="p-3 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <span className="px-2 py-0.5 rounded bg-slate-800 text-violet-300 font-mono text-[10px]">
                  {evt.event_type}
                </span>
                <span className="font-semibold text-white">
                  {evt.from_agent}
                  {evt.to_agent ? ` → ${evt.to_agent}` : ""}
                </span>
                <span className="text-slate-300 truncate max-w-2xl">
                  {evt.payload?.content || JSON.stringify(evt.payload)}
                </span>
              </div>
              <div className="flex items-center gap-3 text-[11px] font-mono text-slate-400">
                {evt.band_event_id && <span>Band ID: {evt.band_event_id.slice(0, 10)}</span>}
                {typeof evt.duration_ms === "number" && <span>{evt.duration_ms}ms</span>}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Connector Message Modal */}
      {selectedHandoff && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-2xl max-w-lg w-full p-5 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-bold text-white">
                Band Handoff: {selectedHandoff.from_agent} → {selectedHandoff.to_agent}
              </h4>
              <button onClick={() => setSelectedHandoff(null)} className="text-slate-400 hover:text-white">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-xs font-mono text-slate-400">
              Band Message ID: {selectedHandoff.band_event_id || "N/A"} · Duration: {selectedHandoff.duration_ms ?? 0}ms
            </div>
            <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-200 whitespace-pre-wrap">
              {selectedHandoff.payload?.content}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
