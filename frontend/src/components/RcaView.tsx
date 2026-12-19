import React from "react";
import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileText,
  HelpCircle,
  ShieldAlert,
  Sparkles,
  XCircle,
} from "lucide-react";
import { api } from "../lib/api";
import { InvestigationDetail } from "../types/api";
import { CopilotView } from "./CopilotView";

interface RcaViewProps {
  incidentId: string | null;
  investigationId: string | null;
  onOpenIncidentCitation: (code: string) => void;
  onLearningNotice: (message: string) => void;
}

export const RcaView: React.FC<RcaViewProps> = ({
  incidentId,
  investigationId,
  onOpenIncidentCitation,
  onLearningNotice,
}) => {
  const [inv, setInv] = React.useState<InvestigationDetail | null>(null);
  const [incDetail, setIncDetail] = React.useState<any>(null);
  const [showBreakdown, setShowBreakdown] = React.useState(false);

  const [notes, setNotes] = React.useState("");
  const [rootCauseConfirmed, setRootCauseConfirmed] = React.useState("");
  const [failedAttemptsInput, setFailedAttemptsInput] = React.useState("");
  const [submitting, setSubmitting] = React.useState(false);
  const [learningBanner, setLearningBanner] = React.useState<string | null>(null);
  const [postmortem, setPostmortem] = React.useState<any>(null);
  const [generatingPm, setGeneratingPm] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const loadData = React.useCallback(async () => {
    setError(null);
    try {
      if (investigationId) {
        const d = await api.getInvestigation(investigationId);
        setInv(d);
      }
      if (incidentId) {
        const inc = await api.getIncident(incidentId);
        setIncDetail(inc);
        if (inc.postmortem) setPostmortem(inc.postmortem);
        if (!investigationId && inc.investigations?.length > 0) {
          const d = await api.getInvestigation(inc.investigations[0].id);
          setInv(d);
        }
      }
    } catch (err: any) {
      setError(err?.message || "Failed to load root cause analysis");
    }
  }, [incidentId, investigationId]);

  React.useEffect(() => {
    loadData();
  }, [loadData]);

  const submitOutcome = async (outcome: "fixed" | "partially_fixed" | "not_fixed") => {
    if (!inv) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.submitFeedback(inv.id, {
        outcome,
        notes: notes.trim() || `Engineer marked incident ${outcome}.`,
        root_cause_confirmed: rootCauseConfirmed.trim() || undefined,
        successful_resolution: outcome === "fixed" ? notes.trim() || undefined : undefined,
        failed_attempts: failedAttemptsInput
          .split("\n")
          .map((x) => x.trim())
          .filter(Boolean),
      });
      setLearningBanner(res.learning_notification);
      onLearningNotice(res.learning_notification);
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Failed to record engineer feedback");
    } finally {
      setSubmitting(false);
    }
  };

  const handleGeneratePostmortem = async () => {
    if (!incDetail?.id) return;
    setGeneratingPm(true);
    setError(null);
    try {
      const pm = await api.generatePostmortem(incDetail.id);
      setPostmortem(pm);
      onLearningNotice(`Postmortem generated and retained for ${incDetail.incident_code}.`);
    } catch (err: any) {
      setError(err?.message || "Failed to generate postmortem");
    } finally {
      setGeneratingPm(false);
    }
  };

  if (!incidentId && !investigationId) {
    return (
      <div className="max-w-4xl mx-auto glass-card border border-slate-800 rounded-2xl p-10 text-center">
        <h2 className="text-lg font-bold text-white">Root Cause Analysis</h2>
        <p className="text-sm text-slate-400 mt-2">
          Investigate an incident from Incident Center to view its diagnosis, confidence breakdown, and feedback loop.
        </p>
      </div>
    );
  }

  const diag = inv?.final_diagnosis;
  const breakdown = inv?.confidence_breakdown;

  return (
    <div className="max-w-[1440px] mx-auto space-y-6">
      {learningBanner && (
        <div className="p-4 rounded-2xl bg-emerald-500/15 border border-emerald-500/40 text-xs text-emerald-200 shadow-[0_0_24px_rgba(16,185,129,0.18)]">
          <strong>Learning Cycle Completed:</strong> {learningBanner}
        </div>
      )}

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">{error}</div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Left 2 Columns: Diagnosis + Evidence + Feedback + Postmortem */}
        <div className="xl:col-span-2 space-y-6">
          {/* Header Diagnosis Card */}
          <div className="glass-card border border-slate-800/90 rounded-2xl p-6 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs font-bold text-violet-300">
                    {incDetail?.incident_code || diag?.incident_code}
                  </span>
                  <span className="text-xs px-2 py-0.5 rounded-full bg-rose-500/15 border border-rose-500/40 text-rose-300">
                    {diag?.severity || incDetail?.severity}
                  </span>
                  {inv?.match_outcome && (
                    <span
                      className={`text-xs px-2.5 py-0.5 rounded-full font-semibold border ${
                        inv.match_outcome === "strong"
                          ? "bg-emerald-500/20 border-emerald-500/40 text-emerald-300"
                          : inv.match_outcome === "partial"
                          ? "bg-amber-500/20 border-amber-500/40 text-amber-300"
                          : "bg-slate-700 border-slate-500 text-slate-200"
                      }`}
                    >
                      {inv.match_outcome.toUpperCase()} MATCH
                    </span>
                  )}
                </div>
                <h1 className="text-xl font-bold text-white mt-1.5">{diag?.title || incDetail?.title}</h1>
              </div>

              {inv && (
                <button
                  onClick={() => setShowBreakdown(!showBreakdown)}
                  className="px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-700 hover:border-violet-400 text-xs text-slate-200 flex items-center gap-1.5"
                >
                  <HelpCircle className="w-3.5 h-3.5 text-violet-400" />
                  Confidence: {inv.confidence_label}
                  {typeof inv.confidence_score === "number" ? ` (${Math.round(inv.confidence_score * 100)}%)` : ""}
                  {showBreakdown ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                </button>
              )}
            </div>

            {/* Expandable Transparent Confidence Breakdown */}
            {showBreakdown && breakdown && (
              <div className="p-4 rounded-xl bg-slate-950/90 border border-slate-800 space-y-2 text-xs">
                <div className="font-semibold text-violet-300">
                  Transparent Confidence Breakdown (computed from measurable signals)
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  {[
                    ["Retrieval Strength", breakdown.retrieval_strength],
                    ["Symptom/Error Overlap", breakdown.symptom_error_overlap],
                    ["Log Alignment", breakdown.log_evidence_alignment],
                    ["Context Alignment", breakdown.context_alignment],
                    ["Pattern Support", breakdown.pattern_support],
                    ["Contradiction Penalty", breakdown.contradiction_penalty],
                    ["Critic Adjustment", breakdown.critic_adjustment],
                    ["Hindsight Score?", breakdown.hindsight_score_provided ? "Real score" : "Rank only"],
                  ].map(([k, v]) => (
                    <div key={String(k)} className="p-2 rounded-lg bg-slate-900 border border-slate-800">
                      <div className="text-[10px] text-slate-400">{k}</div>
                      <div className="font-mono text-white font-semibold">{String(v)}</div>
                    </div>
                  ))}
                </div>
                {inv?.confidence_notes && <div className="text-[11px] text-slate-300">{inv.confidence_notes}</div>}
              </div>
            )}

            <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-1.5">
              <div className="text-xs uppercase tracking-wider text-slate-400 font-semibold">Likely Cause</div>
              <div className="text-sm text-white font-medium">
                {diag?.likely_cause || incDetail?.root_cause || "Investigation pending"}
              </div>
              {diag?.uncertainty_note && (
                <div className="text-xs text-amber-300/90 pt-1">{diag.uncertainty_note}</div>
              )}
            </div>

            {/* What Matches vs What Does Not Match */}
            {(diag?.what_matches?.length > 0 || diag?.what_does_not_match?.length > 0) && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/25 space-y-1">
                  <div className="font-semibold text-emerald-300">What Matches History</div>
                  {(diag?.what_matches || []).map((m: string, i: number) => (
                    <div key={i} className="text-slate-200">• {m}</div>
                  ))}
                </div>
                <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 space-y-1">
                  <div className="font-semibold text-amber-300">What Differs / Unconfirmed</div>
                  {(diag?.what_does_not_match || []).map((m: string, i: number) => (
                    <div key={i} className="text-slate-200">• {m}</div>
                  ))}
                </div>
              </div>
            )}

            {/* Previously Failed Approaches */}
            {diag?.previously_failed_approaches?.length > 0 && (
              <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/35 text-xs text-amber-200 flex items-start gap-2.5">
                <AlertOctagon className="w-4 h-4 shrink-0 mt-0.5 text-amber-400" />
                <div>
                  <strong>Previously Failed Approaches (Do Not Repeat Blindly):</strong>
                  <ul className="list-disc pl-4 mt-1 space-y-0.5">
                    {(diag?.previously_failed_approaches || []).map((ff: string, i: number) => (
                      <li key={i}>{ff}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {/* Recommended Investigation Steps */}
            <div className="space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Recommended Investigation & Remediation Steps
              </div>
              {(diag?.recommended_investigation_steps || []).map((st: any, idx: number) => (
                <div
                  key={idx}
                  className="p-3 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs"
                >
                  <span className="text-slate-100">{st.step}</span>
                  <div className="flex items-center gap-1.5">
                    {!st.from_memory && (
                      <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-600 text-[10px] text-slate-300">
                        Not from organizational memory
                      </span>
                    )}
                    {st.evidence_ref && (
                      <button
                        onClick={() => onOpenIncidentCitation(st.evidence_ref)}
                        className="px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/40 font-mono text-[10px] text-emerald-300"
                      >
                        {st.evidence_ref}
                      </button>
                    )}
                    {st.requires_approval && (
                      <span className="px-2 py-0.5 rounded bg-orange-500/15 border border-orange-500/40 text-[10px] text-orange-300">
                        Requires Engineer Approval
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>

            {/* Risk Flags */}
            {diag?.risk_flags?.length > 0 && (
              <div className="p-3 rounded-xl bg-orange-500/10 border border-orange-500/35 text-xs text-orange-200 space-y-1">
                <div className="font-semibold flex items-center gap-1.5">
                  <ShieldAlert className="w-4 h-4 text-orange-400" />
                  Safety & Critic Flags
                </div>
                {(diag?.risk_flags || []).map((rf: string, i: number) => (
                  <div key={i}>• {rf}</div>
                ))}
              </div>
            )}
          </div>

          {/* Engineer Feedback & Learning Loop Controls */}
          <div className="glass-card border border-slate-800/90 rounded-2xl p-6 space-y-4">
            <h2 className="text-sm font-bold text-white">Engineer Verification & Feedback (Retain to Hindsight)</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Confirmed Root Cause (optional override)</label>
                <input
                  value={rootCauseConfirmed}
                  onChange={(e) => setRootCauseConfirmed(e.target.value)}
                  placeholder="e.g., pgbouncer pool_size misconfiguration"
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Failed Fixes Tried (one per line)</label>
                <input
                  value={failedAttemptsInput}
                  onChange={(e) => setFailedAttemptsInput(e.target.value)}
                  placeholder="e.g., Restarting pods failed"
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
                />
              </div>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Resolution Notes & Lessons Learned</label>
              <textarea
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Describe what worked or did not work so Hindsight remembers for next time..."
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-2">
                <button
                  disabled={submitting || !inv}
                  onClick={() => submitOutcome("fixed")}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white flex items-center gap-1.5 disabled:opacity-50"
                >
                  <CheckCircle2 className="w-4 h-4" />
                  Confirm Fix
                </button>
                <button
                  disabled={submitting || !inv}
                  onClick={() => submitOutcome("partially_fixed")}
                  className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-500 text-xs font-semibold text-white flex items-center gap-1.5 disabled:opacity-50"
                >
                  <AlertTriangle className="w-4 h-4" />
                  Partially Fixed
                </button>
                <button
                  disabled={submitting || !inv}
                  onClick={() => submitOutcome("not_fixed")}
                  className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-xs font-semibold text-white flex items-center gap-1.5 disabled:opacity-50"
                >
                  <XCircle className="w-4 h-4" />
                  Not Resolved
                </button>
              </div>

              <button
                disabled={generatingPm || !incDetail}
                onClick={handleGeneratePostmortem}
                className="px-4 py-2 rounded-xl border border-violet-500/50 bg-violet-500/15 hover:bg-violet-500/25 text-xs font-semibold text-violet-200 flex items-center gap-1.5"
              >
                <FileText className="w-4 h-4" />
                {generatingPm ? "Generating Postmortem..." : "Generate Postmortem"}
              </button>
            </div>
          </div>

          {postmortem && (
            <div className="glass-card border border-slate-800/90 rounded-2xl p-6 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-white">Automatic SRE Postmortem Report</h2>
                <span className="text-[11px] text-emerald-300">Retained in organizational knowledge</span>
              </div>
              <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-200 whitespace-pre-wrap font-mono">
                {postmortem.content_markdown}
              </pre>
            </div>
          )}
        </div>

        {/* Right Column: Scoped Incident Copilot */}
        <div>
          <CopilotView
            incidentId={incDetail?.id || incidentId}
            compact
            onOpenIncidentCitation={onOpenIncidentCitation}
          />
        </div>
      </div>
    </div>
  );
};
