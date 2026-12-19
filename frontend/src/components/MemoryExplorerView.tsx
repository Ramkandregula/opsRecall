import React from "react";
import { AlertOctagon, Brain, ExternalLink, Layers, RefreshCw, Search, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { InvestigationDetail } from "../types/api";

interface MemoryExplorerViewProps {
  currentInvestigationId: string | null;
  focusIncidentCode?: string | null;
  onClearFocus?: () => void;
}

export const MemoryExplorerView: React.FC<MemoryExplorerViewProps> = ({
  currentInvestigationId,
  focusIncidentCode,
  onClearFocus,
}) => {
  const [tab, setTab] = React.useState<"historical" | "retrieval" | "learning">("historical");
  const [records, setRecords] = React.useState<any[]>([]);
  const [learning, setLearning] = React.useState<any[]>([]);
  const [bankId, setBankId] = React.useState("acme-engineering");
  const [originFilter, setOriginFilter] = React.useState("");
  const [searchFilter, setSearchFilter] = React.useState("");
  const [currentInv, setCurrentInv] = React.useState<InvestigationDetail | null>(null);

  const [recallQuery, setRecallQuery] = React.useState("");
  const [recallResults, setRecallResults] = React.useState<any[]>([]);
  const [reflectText, setReflectText] = React.useState<string | null>(null);
  const [loadingQuery, setLoadingQuery] = React.useState(false);
  const [detectingPatterns, setDetectingPatterns] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [patternNotice, setPatternNotice] = React.useState<string | null>(null);

  const loadRecords = React.useCallback(async () => {
    try {
      const res = await api.getMemoryRecords({ data_origin: originFilter || undefined });
      setBankId(res.bank_id);
      setRecords(res.records || []);
      setLearning(res.organizational_learning || []);
    } catch (err: any) {
      setError(err?.message || "Failed to load memory records");
    }
  }, [originFilter]);

  React.useEffect(() => {
    loadRecords();
  }, [loadRecords]);

  React.useEffect(() => {
    if (focusIncidentCode) {
      setTab("historical");
      setSearchFilter(focusIncidentCode);
    }
  }, [focusIncidentCode]);

  React.useEffect(() => {
    if (!currentInvestigationId) return;
    api.getInvestigation(currentInvestigationId).then(setCurrentInv).catch(() => {});
  }, [currentInvestigationId]);

  const handleRecall = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!recallQuery.trim()) return;
    setLoadingQuery(true);
    setError(null);
    try {
      const res = await api.recallMemory(recallQuery);
      setRecallResults(res.results || []);
    } catch (err: any) {
      setError(err?.message || "Hindsight recall failed");
    } finally {
      setLoadingQuery(false);
    }
  };

  const handleReflect = async () => {
    const q =
      recallQuery.trim() ||
      "Analyze recurring production incidents, failed fixes to avoid, and preventive actions.";
    setLoadingQuery(true);
    setError(null);
    setPatternNotice(null);
    try {
      const res = await api.reflectMemory(q);
      setReflectText(res.text);
    } catch (err: any) {
      setError(err?.message || "Hindsight reflect failed");
    } finally {
      setLoadingQuery(false);
    }
  };

  const handleDetectPatterns = async () => {
    setDetectingPatterns(true);
    setError(null);
    setPatternNotice(null);
    try {
      const res = await api.detectPatterns();
      setLearning(res.patterns || []);
      if (res.hindsight_reflection) {
        setReflectText(res.hindsight_reflection);
      }
      if (res.hindsight_error) {
        setPatternNotice(
          `Pattern groups updated (${res.patterns_count ?? (res.patterns || []).length} recurring patterns). Hindsight synthesis note: ${res.hindsight_error}`
        );
      }
    } catch (err: any) {
      setError(err?.message || "Pattern detection failed");
    } finally {
      setDetectingPatterns(false);
    }
  };

  const filteredRecords = records.filter((r) => {
    if (!searchFilter.trim()) return true;
    const s = searchFilter.toLowerCase();
    return (
      String(r.incident_code).toLowerCase().includes(s) ||
      String(r.title).toLowerCase().includes(s) ||
      String(r.service).toLowerCase().includes(s) ||
      String(r.root_cause || "").toLowerCase().includes(s)
    );
  });

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2.5">
            <Brain className="w-6 h-6 text-emerald-400" />
            Organizational Memory Explorer
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Inspect Hindsight bank <code className="text-emerald-300">{bankId}</code> — historical experiences, live
            retrieval evidence, and synthesized patterns.
          </p>
        </div>

        <div className="flex items-center gap-2 bg-slate-900/90 border border-slate-800 rounded-xl p-1">
          {[
            { id: "historical", label: "A. Historical Memories" },
            { id: "retrieval", label: "B. Memory Retrieval" },
            { id: "learning", label: "C. Organizational Learning" },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id as any)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                tab === t.id
                  ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">{error}</div>
      )}

      {/* SECTION A: Historical Memories */}
      {tab === "historical" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 flex-1 max-w-md">
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  value={searchFilter}
                  onChange={(e) => {
                    setSearchFilter(e.target.value);
                    if (!e.target.value && focusIncidentCode) onClearFocus?.();
                  }}
                  placeholder="Filter by INC code, service, root cause..."
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl pl-8 pr-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
                />
              </div>
              {focusIncidentCode && (
                <button
                  onClick={() => {
                    setSearchFilter("");
                    onClearFocus?.();
                  }}
                  className="text-xs text-emerald-300 hover:underline"
                >
                  Clear filter
                </button>
              )}
            </div>

            <div className="flex items-center gap-2 text-xs">
              {["", "synthetic_demo", "real_public"].map((org) => (
                <button
                  key={org || "all"}
                  onClick={() => setOriginFilter(org)}
                  className={`px-2.5 py-1 rounded-lg border ${
                    originFilter === org
                      ? "bg-emerald-500/20 border-emerald-500/40 text-emerald-200"
                      : "bg-slate-900 border-slate-700 text-slate-400"
                  }`}
                >
                  {org === "" ? `All (${records.length})` : org}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {filteredRecords.map((rec) => (
              <div
                key={rec.id}
                className="glass-card border border-slate-800/90 rounded-2xl p-4 space-y-2.5 hover:border-emerald-500/40 transition"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-bold text-emerald-300">{rec.incident_code}</span>
                      <span className="text-xs text-slate-400">· {rec.service}</span>
                      {rec.retained_in_hindsight && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                          Retained
                        </span>
                      )}
                      {rec.no_prior_match && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/30">
                          no_prior_match
                        </span>
                      )}
                    </div>
                    <h3 className="text-sm font-semibold text-white mt-1">{rec.title}</h3>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    <span
                      className={`text-[10px] px-2 py-0.5 rounded border ${
                        rec.data_origin === "real_public"
                          ? "bg-sky-500/10 border-sky-500/35 text-sky-300"
                          : "bg-slate-800 border-slate-700 text-slate-300"
                      }`}
                    >
                      {rec.data_origin}
                    </span>
                    {rec.source_url && (
                      <a
                        href={rec.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-sky-400 hover:text-sky-300"
                        title="Open verified source URL"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    )}
                  </div>
                </div>

                <div className="text-xs text-slate-300">
                  <strong className="text-slate-400">Root Cause:</strong>{" "}
                  {rec.root_cause || <span className="italic text-slate-500">Not confirmed ({rec.verification_status})</span>}
                </div>

                {rec.failed_fixes?.length > 0 && (
                  <div className="p-2 rounded-xl bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200 flex items-start gap-2">
                    <AlertOctagon className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-400" />
                    <div>
                      <strong>Failed Resolution Memory:</strong> {rec.failed_fixes.join(" | ")}
                    </div>
                  </div>
                )}

                {rec.successful_resolution && (
                  <div className="text-xs text-emerald-200/90 bg-emerald-500/10 border border-emerald-500/25 rounded-xl p-2">
                    <strong>Verified Resolution:</strong> {rec.successful_resolution}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500 pt-1">
                  <span>Verification: {rec.verification_status} · Outcome: {rec.outcome}</span>
                  <span>{(rec.pattern_tags || []).join(", ")}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* SECTION B: Memory Retrieval */}
      {tab === "retrieval" && (
        <div className="space-y-6">
          <div className="glass-card border border-slate-800/90 rounded-2xl p-5 space-y-4">
            <h2 className="text-sm font-semibold text-white">
              Memories Retrieved by Hindsight for Current Investigation
            </h2>
            {!currentInv ? (
              <div className="text-xs text-slate-400">
                Run an investigation in Incident Center to inspect its exact Hindsight-retrieved memories here, or query
                Hindsight directly below.
              </div>
            ) : currentInv.retrieved_memories.length === 0 ? (
              <div className="p-3 rounded-xl bg-slate-900/70 border border-slate-800 text-xs text-slate-300">
                No memories were retrieved for investigation {currentInv.id.slice(0, 8)} (Outcome:{" "}
                {currentInv.match_outcome || "pending"}).
              </div>
            ) : (
              <div className="space-y-2.5">
                {currentInv.retrieved_memories.map((mem) => (
                  <div
                    key={mem.id}
                    className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 space-y-1.5"
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-mono font-semibold text-emerald-300">
                        Rank #{mem.rank} · {mem.source_incident_code || mem.hindsight_ref || "Memory Unit"}
                      </span>
                      <span className="font-mono text-[11px] text-slate-300">
                        {typeof mem.score === "number"
                          ? `Hindsight score: ${mem.score.toFixed(3)}`
                          : "Rank order only (score not emitted)"}
                      </span>
                    </div>
                    <p className="text-xs text-slate-200 whitespace-pre-wrap">{mem.memory_text}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Direct Hindsight Recall / Reflect Explorer */}
          <div className="glass-card border border-slate-800/90 rounded-2xl p-5 space-y-4">
            <h2 className="text-sm font-semibold text-white">Live Hindsight Query (Recall & Reflect)</h2>
            <form onSubmit={handleRecall} className="flex flex-wrap gap-2">
              <input
                value={recallQuery}
                onChange={(e) => setRecallQuery(e.target.value)}
                placeholder="Ask Hindsight e.g. 'Previous Payment API 503 incidents and failed fixes'"
                className="flex-1 min-w-[260px] bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={loadingQuery}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white"
              >
                Hindsight Recall
              </button>
              <button
                type="button"
                onClick={handleReflect}
                disabled={loadingQuery}
                className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white"
              >
                Hindsight Reflect
              </button>
            </form>

            {patternNotice && (
            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/35 text-xs text-amber-200">
              {patternNotice}
            </div>
          )}

          {reflectText && (
              <div className="p-4 rounded-xl bg-violet-500/10 border border-violet-500/35 text-xs text-slate-100 whitespace-pre-wrap">
                <div className="font-semibold text-violet-300 mb-1">Hindsight Reflect Synthesis:</div>
                {reflectText}
              </div>
            )}

            {recallResults.length > 0 && (
              <div className="space-y-2">
                {recallResults.map((r) => (
                  <div key={r.id} className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 text-xs space-y-1">
                    <div className="flex justify-between font-mono text-emerald-300">
                      <span>
                        Rank #{r.rank} · {r.source_incident_code || "Unlinked"}
                      </span>
                      <span>
                        {typeof r.score === "number" ? `Score: ${r.score.toFixed(3)}` : "Rank order only"}
                      </span>
                    </div>
                    <div className="text-slate-200">{r.text}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* SECTION C: Organizational Learning */}
      {tab === "learning" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Layers className="w-4 h-4 text-violet-400" />
              Synthesized Failure Patterns & Preventive Insights ({learning.length})
            </h2>
            <button
              onClick={handleDetectPatterns}
              disabled={detectingPatterns}
              className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white flex items-center gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {detectingPatterns ? "Reflecting across history..." : "Detect Patterns with Hindsight"}
            </button>
          </div>

          {patternNotice && (
            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/35 text-xs text-amber-200">
              {patternNotice}
            </div>
          )}

          {reflectText && (
            <div className="p-4 rounded-2xl bg-violet-500/10 border border-violet-500/35 text-xs text-slate-100 whitespace-pre-wrap">
              <div className="font-semibold text-violet-300 mb-1">Hindsight Cross-Incident Reflection:</div>
              {reflectText}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {learning.map((pat) => (
              <div key={pat.id} className="glass-card border border-slate-800/90 rounded-2xl p-5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-bold text-white">{pat.name}</h3>
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-mono bg-violet-500/20 text-violet-200 border border-violet-500/40">
                    {pat.occurrence_count} incidents
                  </span>
                </div>
                <p className="text-xs text-slate-300">{pat.description}</p>
                <div className="flex flex-wrap gap-1.5">
                  {(pat.incident_ids || []).map((code: string) => (
                    <button
                      key={code}
                      onClick={() => {
                        setTab("historical");
                        setSearchFilter(code);
                      }}
                      className="px-2 py-0.5 rounded bg-slate-800 hover:bg-emerald-500/20 border border-slate-700 text-[10px] font-mono text-emerald-300"
                    >
                      {code}
                    </button>
                  ))}
                </div>
                {pat.preventive_action && (
                  <div className="p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/25 text-xs text-emerald-200">
                    <strong>Preventive Action:</strong> {pat.preventive_action}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
