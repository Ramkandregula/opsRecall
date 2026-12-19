import React from "react";
import { Brain, Cpu, GitCompare, Play, Sparkles } from "lucide-react";
import { api } from "../lib/api";

export const BeforeAfterView: React.FC = () => {
  const [title, setTitle] = React.useState("Payment API returning HTTP 503 after config change");
  const [service, setService] = React.useState("Payment Gateway");
  const [description, setDescription] = React.useState(
    "Checkout endpoints started returning HTTP 503 immediately after a deployment configuration push."
  );
  const [logEvidence, setLogEvidence] = React.useState(
    "ERROR: Connection pool exhausted - timeout waiting for connection from pool\nERROR: Database connection timeout after 3000ms\nHTTP 503 Service Unavailable"
  );
  const [running, setRunning] = React.useState(false);
  const [result, setResult] = React.useState<any>(null);
  const [error, setError] = React.useState<string | null>(null);

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await api.runBeforeAfter({
        title,
        service,
        description,
        log_evidence: logEvidence,
        deployment_changes: ["Updated payment DB pool configuration"],
      });
      setResult(res);
    } catch (err: any) {
      setError(err?.message || "Failed to execute Before vs After comparison");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2.5">
            <GitCompare className="w-6 h-6 text-violet-400" />
            Memory Impact: Before vs After
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Same incident, same underlying LLM model — live comparison without Hindsight vs with real recalled
            organizational memory.
          </p>
        </div>

        <button
          onClick={handleRun}
          disabled={running}
          className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-violet-600 to-emerald-600 hover:from-violet-500 hover:to-emerald-500 text-xs font-semibold text-white flex items-center gap-2 shadow-[0_0_24px_rgba(16,185,129,0.25)] disabled:opacity-50"
        >
          <Play className="w-4 h-4" />
          {running ? "Running Both Live LLM Calls..." : "Run Live Before vs After"}
        </button>
      </div>

      {/* Editable Input Scenario */}
      <div className="glass-card border border-slate-800/90 rounded-2xl p-5 grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="space-y-3">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Incident Title</label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Affected Service</label>
            <input
              value={service}
              onChange={(e) => setService(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Description</label>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
            />
          </div>
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Log Evidence</label>
          <textarea
            rows={6}
            value={logEvidence}
            onChange={(e) => setLogEvidence(e.target.value)}
            className="w-full font-mono bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200"
          />
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">{error}</div>
      )}

      {result && (
        <div className="space-y-4">
          <div className="p-3 rounded-xl bg-violet-500/10 border border-violet-500/30 text-xs text-violet-200 flex flex-wrap items-center justify-between gap-2">
            <span>
              <strong>Model Used for Both:</strong> {result.provider}/{result.model}
            </span>
            <span>{result.caption}</span>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Left: Before Memory */}
            <div className="glass-card border border-slate-700/80 rounded-2xl p-5 space-y-3">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="flex items-center gap-2">
                  <Cpu className="w-4 h-4 text-slate-400" />
                  <h2 className="text-sm font-bold text-slate-200">{result.before_memory.label}</h2>
                </div>
                <span className="px-2.5 py-0.5 rounded-full text-[11px] bg-slate-800 text-slate-400 border border-slate-700">
                  0 memories used
                </span>
              </div>
              <div className="text-xs text-slate-300 whitespace-pre-wrap leading-relaxed">
                {result.before_memory.response}
              </div>
            </div>

            {/* Right: After Memory */}
            <div className="glass-card border border-emerald-500/50 shadow-[0_0_28px_rgba(16,185,129,0.16)] rounded-2xl p-5 space-y-3">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="flex items-center gap-2">
                  <Brain className="w-4 h-4 text-emerald-400" />
                  <h2 className="text-sm font-bold text-emerald-300">{result.after_memory.label}</h2>
                </div>
                <span className="px-2.5 py-0.5 rounded-full text-[11px] bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">
                  {result.after_memory.memories_used} Hindsight memories used
                </span>
              </div>
              <div className="text-xs text-slate-100 whitespace-pre-wrap leading-relaxed">
                {result.after_memory.response}
              </div>

              {result.after_memory.recalled_memories?.length > 0 && (
                <div className="pt-3 border-t border-slate-800 space-y-1.5">
                  <div className="text-[11px] font-semibold text-emerald-300 uppercase tracking-wider">
                    Grounded in Recalled Memories:
                  </div>
                  {result.after_memory.recalled_memories.map((m: any) => (
                    <div
                      key={m.rank}
                      className="p-2 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-[11px] text-slate-300"
                    >
                      <strong className="font-mono text-emerald-300">
                        #{m.rank} {m.source_incident_code || "Memory"}:
                      </strong>{" "}
                      {m.text}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
