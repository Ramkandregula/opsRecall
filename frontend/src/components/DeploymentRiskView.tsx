import React from "react";
import { AlertTriangle, CheckSquare, ShieldAlert } from "lucide-react";
import { api } from "../lib/api";

interface DeploymentRiskViewProps {
  onOpenIncidentCitation: (code: string) => void;
}

export const DeploymentRiskView: React.FC<DeploymentRiskViewProps> = ({ onOpenIncidentCitation }) => {
  const [service, setService] = React.useState("Payment Gateway");
  const [changeDescription, setChangeDescription] = React.useState("Database connection pool increased");
  const [version, setVersion] = React.useState("2.4.1");
  const [assessing, setAssessing] = React.useState(false);
  const [assessment, setAssessment] = React.useState<any>(null);
  const [history, setHistory] = React.useState<any[]>([]);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    api.listDeployments().then(setHistory).catch(() => {});
  }, []);

  const handleAssess = async (e: React.FormEvent) => {
    e.preventDefault();
    setAssessing(true);
    setError(null);
    try {
      const res = await api.assessDeployment({
        service,
        change_description: changeDescription,
        version,
      });
      setAssessment(res);
      const list = await api.listDeployments();
      setHistory(list);
    } catch (err: any) {
      setError(err?.message || "Failed to assess deployment risk");
    } finally {
      setAssessing(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2.5">
          <ShieldAlert className="w-6 h-6 text-amber-400" />
          Deployment Risk Advisor
        </h1>
        <p className="text-sm text-slate-400 mt-1">
          Historical risk advisory before production rollouts. Advisory only — OpsRecall never auto-blocks deployments.
        </p>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">{error}</div>
      )}

      <form onSubmit={handleAssess} className="glass-card border border-slate-800/90 rounded-2xl p-5 grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
        <div>
          <label className="block text-xs text-slate-400 mb-1">Service</label>
          <input
            required
            value={service}
            onChange={(e) => setService(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
          />
        </div>
        <div className="md:col-span-2">
          <label className="block text-xs text-slate-400 mb-1">Change Description</label>
          <input
            required
            value={changeDescription}
            onChange={(e) => setChangeDescription(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
          />
        </div>
        <div className="flex gap-2">
          <div className="flex-1">
            <label className="block text-xs text-slate-400 mb-1">Version</label>
            <input
              required
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
            />
          </div>
          <button
            type="submit"
            disabled={assessing}
            className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-500 text-xs font-semibold text-white h-[34px] mt-auto"
          >
            {assessing ? "Checking..." : "Assess Risk"}
          </button>
        </div>
      </form>

      {assessment && (
        <div className="glass-card border border-amber-500/45 rounded-2xl p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/20 border border-amber-500/40 text-amber-300">
                {assessment.risk_level}
              </span>
              <h2 className="text-base font-bold text-white mt-2">
                {assessment.service} {assessment.version} — {assessment.change_description}
              </h2>
            </div>
            <span className="px-2.5 py-1 rounded-lg bg-slate-900 border border-slate-700 text-[11px] text-slate-300">
              Advisory Only · Auto-Block: Disabled
            </span>
          </div>

          <div className="text-xs text-slate-400">{assessment.disclaimer}</div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-2">
              <div className="text-xs font-semibold text-amber-300 flex items-center gap-1.5">
                <AlertTriangle className="w-4 h-4" />
                Historical Reasons
              </div>
              <ul className="space-y-1.5 text-xs text-slate-200">
                {(assessment.historical_reasons || []).map((r: string, i: number) => (
                  <li key={i}>• {r}</li>
                ))}
              </ul>
              {assessment.matched_incident_codes?.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-2">
                  {assessment.matched_incident_codes.map((code: string) => (
                    <button
                      key={code}
                      onClick={() => onOpenIncidentCitation(code)}
                      className="px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/40 font-mono text-[10px] text-emerald-300"
                    >
                      {code}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-2">
              <div className="text-xs font-semibold text-emerald-300 flex items-center gap-1.5">
                <CheckSquare className="w-4 h-4" />
                Recommended Pre-Deploy Checks
              </div>
              <ul className="space-y-1.5 text-xs text-slate-200">
                {(assessment.recommended_checks || []).map((c: string, i: number) => (
                  <li key={i}>• {c}</li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}

      {history.length > 0 && (
        <div className="glass-card border border-slate-800/90 rounded-2xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white">Recent Risk Advisories</h3>
          <div className="space-y-2">
            {history.map((d) => (
              <div
                key={d.id}
                className="p-3 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs"
              >
                <div>
                  <strong className="text-white">{d.service}</strong> <span className="font-mono text-slate-400">{d.version}</span> —{" "}
                  <span className="text-slate-300">{d.change_description}</span>
                </div>
                <span className="px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-amber-300">
                  {d.risk_level}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
