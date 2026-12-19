import React from "react";
import { Brain, MessageSquareCode, Send } from "lucide-react";
import { api } from "../lib/api";
import { CopilotTurn, IncidentItem } from "../types/api";

interface CopilotViewProps {
  incidentId?: string | null;
  compact?: boolean;
  onOpenIncidentCitation: (incidentCode: string) => void;
}

const SUGGESTED_QUESTIONS = [
  "Why is this happening?",
  "Did restarting work before?",
  "What should I check now?",
  "What did we learn from the last similar incident?",
];

export const CopilotView: React.FC<CopilotViewProps> = ({
  incidentId,
  compact = false,
  onOpenIncidentCitation,
}) => {
  const [selectedIncidentId, setSelectedIncidentId] = React.useState<string>(incidentId || "");
  const [incidents, setIncidents] = React.useState<IncidentItem[]>([]);
  const [conversationId, setConversationId] = React.useState<string | null>(null);
  const [turns, setTurns] = React.useState<CopilotTurn[]>([]);
  const [input, setInput] = React.useState("");
  const [sending, setSending] = React.useState(false);

  React.useEffect(() => {
    if (incidentId) setSelectedIncidentId(incidentId);
  }, [incidentId]);

  React.useEffect(() => {
    if (!compact) {
      api.listIncidents().then(setIncidents).catch(() => {});
    }
  }, [compact]);

  const sendMessage = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || sending) return;
    setSending(true);
    setInput("");
    setTurns((prev) => [
      ...prev,
      { role: "user", content: trimmed, cited_incidents: [], recalled_count: 0 },
    ]);

    try {
      const res = await api.copilotChat({
        message: trimmed,
        incident_id: selectedIncidentId || null,
        conversation_id: conversationId,
      });
      setConversationId(res.conversation_id);
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: res.answer,
          cited_incidents: res.cited_incidents || [],
          answer_source: res.answer_source,
          recalled_count: res.recalled_count ?? 0,
          confidence_label: res.confidence_label,
        },
      ]);
    } catch (err: any) {
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `Copilot error: ${err?.message || "request failed"}`,
          cited_incidents: [],
          answer_source: "error",
          recalled_count: 0,
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  return (
    <div
      className={`glass-card border border-slate-800/90 rounded-2xl flex flex-col ${
        compact ? "h-[540px]" : "max-w-5xl mx-auto h-[calc(100vh-11rem)]"
      }`}
    >
      <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <MessageSquareCode className="w-4 h-4 text-violet-400" />
          <span className="text-sm font-semibold text-white">AI Incident Copilot</span>
        </div>
        {!compact && (
          <select
            value={selectedIncidentId}
            onChange={(e) => setSelectedIncidentId(e.target.value)}
            className="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-xs text-slate-200 max-w-xs"
          >
            <option value="">Organization-wide memory context</option>
            {incidents.map((inc) => (
              <option key={inc.id} value={inc.id}>
                {inc.incident_code}: {inc.title.slice(0, 48)}
              </option>
            ))}
          </select>
        )}
      </div>

      {/* Suggested Question Chips */}
      <div className="px-4 py-2 border-b border-slate-800/60 flex flex-wrap gap-1.5">
        {SUGGESTED_QUESTIONS.map((q) => (
          <button
            key={q}
            onClick={() => sendMessage(q)}
            disabled={sending}
            className="px-2.5 py-1 rounded-lg bg-slate-900 hover:bg-violet-500/20 border border-slate-700 hover:border-violet-500/40 text-[11px] text-slate-300 transition"
          >
            {q}
          </button>
        ))}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {turns.length === 0 && (
          <div className="text-xs text-slate-400 text-center py-8">
            Ask anything about the current incident, past incidents, failed fixes, or deployment history. Every
            in-scope question runs a fresh Hindsight recall.
          </div>
        )}
        {turns.map((turn, idx) => (
          <div
            key={idx}
            className={`flex flex-col ${turn.role === "user" ? "items-end" : "items-start"}`}
          >
            <div
              className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-xs whitespace-pre-wrap leading-relaxed ${
                turn.role === "user"
                  ? "bg-violet-600/30 border border-violet-500/40 text-white"
                  : "bg-slate-900/90 border border-slate-700/80 text-slate-200"
              }`}
            >
              {turn.content}
            </div>
            {turn.role === "assistant" && (
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px]">
                <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300 flex items-center gap-1">
                  <Brain className="w-3 h-3 text-emerald-400" />
                  Recalled {turn.recalled_count} memories
                </span>
                {turn.answer_source && (
                  <span className="px-2 py-0.5 rounded bg-violet-500/15 border border-violet-500/30 text-violet-300">
                    source: {turn.answer_source}
                  </span>
                )}
                {turn.cited_incidents.map((code) => (
                  <button
                    key={code}
                    onClick={() => onOpenIncidentCitation(code)}
                    className="px-2 py-0.5 rounded bg-emerald-500/15 hover:bg-emerald-500/30 border border-emerald-500/40 font-mono text-emerald-300"
                  >
                    {code}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Input */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage(input);
        }}
        className="p-3 border-t border-slate-800 flex items-center gap-2"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask Copilot about root causes, failed fixes, or history..."
          className="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:border-violet-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="px-3.5 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold flex items-center gap-1 disabled:opacity-50"
        >
          <Send className="w-3.5 h-3.5" />
          Send
        </button>
      </form>
    </div>
  );
};
