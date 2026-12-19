import React from "react";
import { AlertTriangle, Check, Copy, ExternalLink, Play, Plus, Sparkles, Upload, Webhook } from "lucide-react";
import { api, getToken } from "../lib/api";
import { HealthStatus, IncidentItem } from "../types/api";

interface IncidentCenterViewProps {
  health?: HealthStatus | null;
  searchQuery: string;
  prefillScenario?: Record<string, any> | null;
  onClearPrefill?: () => void;
  onInvestigationStarted: (incidentId: string, investigationId: string, roomId: string) => void;
  onOpenRca: (incidentId: string, investigationId?: string | null) => void;
}

const SAMPLE_SCENARIOS = [
  {
    label: "Payment API 503",
    title: "Payment API returning HTTP 503",
    service: "Payment Gateway",
    severity: "critical",
    description:
      "Payment Gateway returning HTTP 503 Service Unavailable across /v1/charges immediately after config update.",
    deployment_changes: "Updated payment DB pool configuration in v2.4.1",
    error_messages: "ERROR: Connection pool exhausted\nERROR: Database connection timeout\nHTTP 503 Service Unavailable",
    log_evidence:
      "2026-12-16T10:00:14Z ERROR payment-api: Connection pool exhausted - timeout waiting for connection\n2026-12-16T10:00:16Z ERROR payment-api: Database connection timeout after 3000ms\n2026-12-16T10:00:18Z ERROR payment-gateway: HTTP 503 Service Unavailable",
  },
  {
    label: "Payment 503 (Network Mismatch)",
    title: "Payment API HTTP 503 with upstream DNS & routing errors",
    service: "Payment Gateway",
    severity: "critical",
    description:
      "Payment Gateway returning HTTP 503 Service Unavailable, but database connections are idle and logs show DNS/route failures.",
    deployment_changes: "Updated VPC route table in eu-west-1",
    error_messages: "ERROR: connect: no route to host\nERROR: DNS resolution failed (NXDOMAIN)\nHTTP 503 Service Unavailable",
    log_evidence:
      "2026-12-16T11:12:10Z ERROR payment-gateway: dial tcp 10.42.8.19:8443: connect: no route to host\n2026-12-16T11:12:12Z ERROR payment-gateway: DNS resolution failed (NXDOMAIN)\n2026-12-16T11:12:18Z ERROR payment-gateway: HTTP 503 Service Unavailable",
  },
  {
    label: "Login failing",
    title: "Authentication 401 unauthorized token errors",
    service: "Authentication",
    severity: "critical",
    description: "Users unable to log in; JWT bearer token verification failing across API gateway.",
    deployment_changes: "Rotated JWKS signing key config",
    error_messages: "ERROR: JWT validation failed: invalid signature\nHTTP 401 Unauthorized",
    log_evidence:
      "2026-12-16T12:04:19Z ERROR auth-service: JWT validation failed: invalid signature\n2026-12-16T12:04:22Z ERROR auth-service: HTTP 401 Unauthorized on /oauth/token/verify",
  },
  {
    label: "Slow database",
    title: "Database query latency and lock timeouts on orders",
    service: "Database",
    severity: "high",
    description: "Primary database queries timing out with ShareLock contention and 504 gateway errors.",
    deployment_changes: "Deployed reporting batch query v1.8",
    error_messages: "ERROR: Deadlock detected\nERROR: statement timeout exceeded",
    log_evidence:
      "2026-12-16T13:18:02Z WARN orders-db: slow query 14200ms sequential scan on orders_ledger\n2026-12-16T13:18:10Z ERROR orders-db: Deadlock detected while waiting for ShareLock",
  },
  {
    label: "Failed deployment",
    title: "Checkout service CrashLoopBackOff after release",
    service: "Deployment",
    severity: "high",
    description: "Release rollout v3.8.0 failed readiness probes with ModuleNotFoundError and 502 errors.",
    deployment_changes: "Deployed checkout-service v3.8.0",
    error_messages: "ERROR: ModuleNotFoundError: No module named 'stripe_webhook_validator'\nHTTP 502 Bad Gateway",
    log_evidence:
      "2026-12-16T14:22:18Z ERROR kubelet: Pod checkout-service CrashLoopBackOff (exit code 1)\n2026-12-16T14:22:20Z ERROR checkout-service: ModuleNotFoundError",
  },
  {
    label: "Delayed notifications",
    title: "Notification delivery delays and Kafka lag",
    service: "Notification",
    severity: "medium",
    description: "Email receipts and webhook notifications delayed by >15 minutes as Kafka lag grows.",
    deployment_changes: "Marketing blast campaign increased event volume",
    error_messages: "WARN: Kafka consumer lag reached 184,200 messages\nERROR: Queue depth critical",
    log_evidence:
      "2026-12-16T15:05:00Z WARN notification-worker: Kafka consumer lag 184200\n2026-12-16T15:05:14Z ERROR notification-worker: Queue depth critical - worker pool starved",
  },
  {
    label: "Novel Incident (No Match)",
    title: "Quantum HSM firmware checksum mismatch on cold boot",
    service: "Hardware Custody Vault",
    severity: "high",
    description:
      "Custom PCI HSM card failed firmware attestation check after chassis swap; never seen before in team history.",
    deployment_changes: "Replaced PCIe HSM board slot-3",
    error_messages: "ERROR: HSM_FIRMWARE_ATTESTATION_FAIL 0x9F21",
    log_evidence:
      "2026-12-16T16:40:01Z ERROR hsm-daemon: HSM_FIRMWARE_ATTESTATION_FAIL code=0x9F21 slot=3",
  },
];

export const IncidentCenterView: React.FC<IncidentCenterViewProps> = ({
  health,
  searchQuery,
  prefillScenario,
  onClearPrefill,
  onInvestigationStarted,
  onOpenRca,
}) => {
  const [incidents, setIncidents] = React.useState<IncidentItem[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [submitting, setSubmitting] = React.useState(false);
  const [investigatingId, setInvestigatingId] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);
  const [originFilter, setOriginFilter] = React.useState<string>("");
  const [webhookBusy, setWebhookBusy] = React.useState<string | null>(null);
  const [showWebhookCurl, setShowWebhookCurl] = React.useState(false);
  const [copiedCurl, setCopiedCurl] = React.useState(false);

  const [title, setTitle] = React.useState("");
  const [severity, setSeverity] = React.useState<"critical" | "high" | "medium" | "low">("critical");
  const [service, setService] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [deploymentChanges, setDeploymentChanges] = React.useState("");
  const [errorMessages, setErrorMessages] = React.useState("");
  const [logEvidence, setLogEvidence] = React.useState("");

  const fetchIncidents = React.useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.listIncidents({
        search: searchQuery || undefined,
        data_origin: originFilter || undefined,
      });
      setIncidents(list);
    } catch (err: any) {
      setError(err?.message || "Failed to load incidents");
    } finally {
      setLoading(false);
    }
  }, [searchQuery, originFilter]);

  React.useEffect(() => {
    fetchIncidents();
  }, [fetchIncidents]);

  React.useEffect(() => {
    if (prefillScenario) {
      setTitle(prefillScenario.title || "");
      setService(prefillScenario.service || "");
      setSeverity(prefillScenario.severity || "high");
      setDescription(prefillScenario.description || "");
      setDeploymentChanges(prefillScenario.deployment_changes || "");
      setErrorMessages(prefillScenario.error_messages || "");
      setLogEvidence(prefillScenario.log_evidence || "");
      onClearPrefill?.();
    }
  }, [prefillScenario, onClearPrefill]);

  const applySample = (s: (typeof SAMPLE_SCENARIOS)[number]) => {
    setTitle(s.title);
    setService(s.service);
    setSeverity(s.severity as any);
    setDescription(s.description);
    setDeploymentChanges(s.deployment_changes);
    setErrorMessages(s.error_messages);
    setLogEvidence(s.log_evidence);
    setError(null);
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setLogEvidence(String(reader.result || ""));
    };
    reader.readAsText(file);
  };

  const handleSubmitAndInvestigate = async (e: React.FormEvent, autoInvestigate: boolean) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setNotice(null);
    let created: IncidentItem | null = null;
    try {
      created = await api.createIncident({
        title,
        severity,
        service,
        description,
        deployment_changes: deploymentChanges
          .split("\n")
          .map((x) => x.trim())
          .filter(Boolean),
        error_messages: errorMessages
          .split("\n")
          .map((x) => x.trim())
          .filter(Boolean),
        log_evidence: logEvidence,
      });
      setNotice(`Incident ${created.incident_code} created and saved.`);
      await fetchIncidents();
      if (autoInvestigate) {
        setInvestigatingId(created.id);
        const res = await api.investigateIncident(created.id, false);
        onInvestigationStarted(created.id, res.investigation_id, res.band_room_id);
      }
    } catch (err: any) {
      if (created) {
        setError(
          `Incident ${created.incident_code} was saved, but Band investigation could not start: ${
            err?.message || "Band room launch failed"
          }`
        );
      } else {
        setError(err?.message || "Failed to submit incident");
      }
    } finally {
      setSubmitting(false);
      setInvestigatingId(null);
    }
  };

  const handleInvestigateExisting = async (inc: IncidentItem) => {
    setError(null);
    setNotice(null);
    setInvestigatingId(inc.id);
    try {
      const res = await api.investigateIncident(inc.id, false);
      onInvestigationStarted(inc.id, res.investigation_id, res.band_room_id);
    } catch (err: any) {
      setError(err?.message || "Failed to start Band investigation");
    } finally {
      setInvestigatingId(null);
    }
  };

  const handleSimulateWebhook = async (kind: "alertmanager" | "pagerduty") => {
    setError(null);
    setNotice(null);
    setWebhookBusy(kind);
    const ts = new Date().toISOString();
    const payload =
      kind === "alertmanager"
        ? {
            receiver: "opsrecall-webhook",
            status: "firing",
            alerts: [
              {
                status: "firing",
                startsAt: ts,
                labels: {
                  alertname: "PaymentGatewayHTTP503Spike",
                  service: "Payment Gateway",
                  severity: "critical",
                  version: "v2.4.9",
                  env: "production",
                },
                annotations: {
                  summary: "Alertmanager: Payment Gateway returning HTTP 503 across /v1/charges",
                  description:
                    "5xx error ratio exceeded 18% immediately after pool configuration rollout v2.4.9.",
                  error: "ERROR: Connection pool exhausted - timeout waiting for DB connection",
                  log_evidence: `${ts} ERROR payment-api: Connection pool exhausted - timeout waiting for connection\n${ts} ERROR payment-gateway: HTTP 503 Service Unavailable on /v1/charges`,
                },
              },
            ],
          }
        : {
            event: {
              event_type: "incident.triggered",
              data: {
                title: "PagerDuty: Authentication JWT signature verification failing (HTTP 401)",
                urgency: "high",
                priority: { summary: "P1" },
                service: { summary: "Authentication" },
                created_at: ts,
                body: {
                  details: {
                    description:
                      "Elevated 401 Unauthorized responses across /oauth/token/verify following JWKS key rotation.",
                    deployment_changes: ["Rotated JWKS signing key config (auth-v4.1.2)"],
                    log_evidence: `${ts} ERROR auth-service: JWT validation failed: invalid signature\n${ts} ERROR auth-service: HTTP 401 Unauthorized`,
                  },
                },
              },
            },
          };

    try {
      const res = await api.ingestWebhookAlert(payload, kind, true);
      await fetchIncidents();
      if (res.investigation_started && res.investigation_id && res.band_room_id) {
        onInvestigationStarted(res.incident.id, res.investigation_id, res.band_room_id);
      } else {
        setNotice(
          `Webhook (${res.detected_source}) created ${res.incident.incident_code}.${
            res.band_error ? ` Band auto-investigate unavailable: ${res.band_error}` : ""
          }`
        );
      }
    } catch (err: any) {
      setError(err?.message || "Webhook simulation failed");
    } finally {
      setWebhookBusy(null);
    }
  };

  const webhookCurlExample = React.useMemo(() => {
    const token = getToken() || "<YOUR_JWT_TOKEN>";
    return `curl -X POST "http://localhost:8000/incidents/webhooks/alert?source=alertmanager&auto_investigate=true" \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer ${token}" \\
  -d '{"alerts":[{"status":"firing","labels":{"alertname":"PaymentGateway503","service":"Payment Gateway","severity":"critical"},"annotations":{"summary":"Payment API HTTP 503 spike","log_evidence":"ERROR: Connection pool exhausted"}}]}'`;
  }, []);

  const handleCopyWebhookCurl = async () => {
    try {
      await navigator.clipboard.writeText(webhookCurlExample);
      setCopiedCurl(true);
      setTimeout(() => setCopiedCurl(false), 1800);
    } catch {
      // clipboard blocked in headless context; toggle preview stays readable
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white tracking-tight">Incident Center</h1>
          <p className="text-sm text-slate-400 mt-1">
            Submit live incidents or logs and launch a Band multi-agent room backed by Hindsight memory.
          </p>
        </div>
      </div>

      {health && !health.band.configured && (
        <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/35 text-xs text-amber-200 flex items-start gap-2.5">
          <AlertTriangle className="w-4 h-4 text-amber-300 shrink-0 mt-0.5" />
          <div>
            <strong>Band AI credentials are not configured in <code>.env</code>.</strong>{" "}
            You can click <strong>Save Draft Only</strong> to create incidents in PostgreSQL now. Launching a live
            5-agent room (<strong>Create &amp; Investigate with Band AI</strong> or <strong>Investigate</strong>)
            requires setting <code>BAND_USER_API_KEY</code> (or all 5 <code>BAND_*</code> agent keys) in{" "}
            <code>.env</code> — OpsRecall never fakes Band agent activity.
          </div>
        </div>
      )}

      {notice && (
        <div className="p-3.5 rounded-xl bg-emerald-500/15 border border-emerald-500/40 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-500/15 border border-rose-500/40 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* Create New Incident Form */}
      <div className="glass-card border border-slate-800/90 rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Plus className="w-4 h-4 text-violet-400" />
            Create New Incident
          </h2>
          <div className="flex flex-wrap gap-1.5">
            {SAMPLE_SCENARIOS.map((s) => (
              <button
                key={s.label}
                type="button"
                onClick={() => applySample(s)}
                className="px-2.5 py-1 rounded-lg bg-slate-800/80 hover:bg-violet-500/20 border border-slate-700 hover:border-violet-500/50 text-[11px] font-medium text-slate-200 transition"
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={(e) => handleSubmitAndInvestigate(e, true)} className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Incident Title</label>
            <input
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g., Payment API returning HTTP 503"
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:border-violet-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Affected Service</label>
            <input
              required
              value={service}
              onChange={(e) => setService(e.target.value)}
              placeholder="e.g., Payment Gateway"
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:border-violet-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Severity</label>
            <select
              value={severity}
              onChange={(e) => setSeverity(e.target.value as any)}
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:border-violet-500 focus:outline-none"
            >
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="block text-xs font-medium text-slate-400 mb-1">Symptoms & Description</label>
            <textarea
              required
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Describe what is failing, blast radius, and recent behavior..."
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:border-violet-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Recent Deployment / Config Changes</label>
            <textarea
              rows={2}
              value={deploymentChanges}
              onChange={(e) => setDeploymentChanges(e.target.value)}
              placeholder="One change per line..."
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:border-violet-500 focus:outline-none"
            />
          </div>

          <div className="md:col-span-2">
            <div className="flex items-center justify-between mb-1">
              <label className="text-xs font-medium text-slate-400">Raw Log Evidence</label>
              <label className="text-[11px] text-violet-300 hover:underline cursor-pointer flex items-center gap-1">
                <Upload className="w-3 h-3" />
                Upload .log file
                <input type="file" accept=".log,.txt,.json" onChange={handleFileUpload} className="hidden" />
              </label>
            </div>
            <textarea
              rows={3}
              value={logEvidence}
              onChange={(e) => setLogEvidence(e.target.value)}
              placeholder="Paste stack traces, HTTP 503/502 errors, or DB connection warnings..."
              className="w-full font-mono text-xs bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-slate-200 focus:border-violet-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Error Signatures (one per line)</label>
            <textarea
              rows={3}
              value={errorMessages}
              onChange={(e) => setErrorMessages(e.target.value)}
              placeholder="ERROR: Connection pool exhausted"
              className="w-full font-mono text-xs bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-slate-200 focus:border-violet-500 focus:outline-none"
            />
          </div>

          <div className="md:col-span-3 flex items-center justify-end gap-3 pt-1">
            <button
              type="button"
              disabled={submitting}
              onClick={(e) => handleSubmitAndInvestigate(e as any, false)}
              className="px-4 py-2 rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 text-xs font-semibold text-slate-200"
            >
              Save Draft Only
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-5 py-2 rounded-xl bg-gradient-to-r from-violet-600 to-indigo-600 hover:from-violet-500 hover:to-indigo-500 text-xs font-semibold text-white flex items-center gap-2 shadow-[0_0_24px_rgba(139,92,246,0.4)] disabled:opacity-50"
            >
              <Sparkles className="w-4 h-4" />
              {submitting ? "Launching Band Room..." : "Create & Investigate with Band AI"}
            </button>
          </div>
        </form>
      </div>

      {/* Live Alert Webhook Ingestion */}
      <div className="glass-card border border-slate-800/90 rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <div className="text-xs font-semibold text-white flex items-center gap-2">
              <Webhook className="w-4 h-4 text-emerald-400" />
              Live Alert Webhook Endpoint (Alertmanager · PagerDuty · Datadog)
            </div>
            <p className="text-[11px] text-slate-400">
              Send real monitoring webhooks to{" "}
              <code className="text-emerald-300">POST /incidents/webhooks/alert</code> to auto-create incidents and
              launch the 5-agent Band room.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={webhookBusy !== null}
              onClick={() => handleSimulateWebhook("alertmanager")}
              className="px-3 py-1.5 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-[11px] font-semibold text-emerald-200 transition disabled:opacity-50"
            >
              {webhookBusy === "alertmanager" ? "Sending Alertmanager..." : "Send Test Alertmanager Webhook"}
            </button>
            <button
              type="button"
              disabled={webhookBusy !== null}
              onClick={() => handleSimulateWebhook("pagerduty")}
              className="px-3 py-1.5 rounded-lg bg-sky-600/20 hover:bg-sky-600/35 border border-sky-500/40 text-[11px] font-semibold text-sky-200 transition disabled:opacity-50"
            >
              {webhookBusy === "pagerduty" ? "Sending PagerDuty..." : "Send Test PagerDuty Webhook"}
            </button>
            <button
              type="button"
              onClick={() => setShowWebhookCurl((prev) => !prev)}
              className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] font-medium text-slate-300"
            >
              {showWebhookCurl ? "Hide curl" : "Show curl"}
            </button>
          </div>
        </div>

        {showWebhookCurl && (
          <div className="relative rounded-xl bg-slate-950/90 border border-slate-800 p-3">
            <button
              type="button"
              onClick={handleCopyWebhookCurl}
              className="absolute top-2.5 right-2.5 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[10px] text-slate-200 flex items-center gap-1"
            >
              {copiedCurl ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
              {copiedCurl ? "Copied" : "Copy"}
            </button>
            <pre className="text-[11px] font-mono text-slate-300 overflow-x-auto pr-16 whitespace-pre-wrap break-all">
              {webhookCurlExample}
            </pre>
          </div>
        )}
      </div>

      {/* Incident List */}
      <div className="glass-card border border-slate-800/90 rounded-2xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h2 className="text-sm font-semibold text-white">
            Organization Incidents ({incidents.length})
          </h2>
          <div className="flex items-center gap-2 text-xs">
            {["", "synthetic_demo", "real_public"].map((org) => (
              <button
                key={org || "all"}
                onClick={() => setOriginFilter(org)}
                className={`px-2.5 py-1 rounded-lg border ${
                  originFilter === org
                    ? "bg-violet-500/20 border-violet-500/50 text-violet-200"
                    : "bg-slate-900 border-slate-700 text-slate-400"
                }`}
              >
                {org === "" ? "All Origins" : org === "real_public" ? "Real Public" : "Synthetic Demo"}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="text-sm text-slate-400 py-6">Loading incidents...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                  <th className="py-2.5 px-3">Code</th>
                  <th className="py-2.5 px-3">Title & Service</th>
                  <th className="py-2.5 px-3">Severity</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3">Origin / Verification</th>
                  <th className="py-2.5 px-3">Match</th>
                  <th className="py-2.5 px-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 text-sm">
                {incidents.map((inc) => (
                  <tr key={inc.id} className="hover:bg-slate-800/30 transition">
                    <td className="py-3 px-3 font-mono text-xs font-semibold text-violet-300">
                      {inc.incident_code}
                    </td>
                    <td className="py-3 px-3">
                      <div className="font-medium text-white line-clamp-1">{inc.title}</div>
                      <div className="text-xs text-slate-400">{inc.service}</div>
                    </td>
                    <td className="py-3 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                          inc.severity === "critical"
                            ? "bg-rose-500/15 border-rose-500/40 text-rose-300"
                            : inc.severity === "high"
                            ? "bg-amber-500/15 border-amber-500/40 text-amber-300"
                            : "bg-sky-500/15 border-sky-500/40 text-sky-300"
                        }`}
                      >
                        {inc.severity}
                      </span>
                    </td>
                    <td className="py-3 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] border ${
                          inc.status === "resolved"
                            ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                            : "bg-amber-500/15 border-amber-500/40 text-amber-300"
                        }`}
                      >
                        {inc.status}
                      </span>
                    </td>
                    <td className="py-3 px-3 text-xs">
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] border ${
                            inc.data_origin === "real_public"
                              ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-300"
                              : "bg-slate-800 border-slate-600 text-slate-300"
                          }`}
                        >
                          {inc.data_origin}
                        </span>
                        {inc.source_url && (
                          <a
                            href={inc.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sky-400 hover:text-sky-300"
                            title="Source Postmortem / Log URL"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                          </a>
                        )}
                      </div>
                      <div className="text-[10px] text-slate-500 mt-0.5">{inc.verification_status}</div>
                    </td>
                    <td className="py-3 px-3 text-xs">
                      {inc.match_status !== "pending" ? (
                        <span className="text-slate-200">
                          {inc.match_status} {inc.match_confidence_label ? `(${inc.match_confidence_label})` : ""}
                        </span>
                      ) : (
                        <span className="text-slate-500">—</span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right">
                      <div className="inline-flex items-center gap-2">
                        {inc.latest_investigation_id && (
                          <button
                            onClick={() => onOpenRca(inc.id, inc.latest_investigation_id)}
                            className="px-2.5 py-1 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 text-xs text-slate-200"
                          >
                            Diagnosis
                          </button>
                        )}
                        <button
                          onClick={() => handleInvestigateExisting(inc)}
                          disabled={investigatingId === inc.id}
                          className="px-3 py-1 rounded-lg bg-violet-600/80 hover:bg-violet-500 text-xs font-medium text-white inline-flex items-center gap-1 disabled:opacity-50"
                        >
                          <Play className="w-3 h-3" />
                          {investigatingId === inc.id ? "Starting..." : "Investigate"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
