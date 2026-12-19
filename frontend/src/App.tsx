import React from "react";
import { RefreshCw, X } from "lucide-react";
import { AgentRoomView } from "./components/AgentRoomView";
import { BeforeAfterView } from "./components/BeforeAfterView";
import { CopilotView } from "./components/CopilotView";
import { DeploymentRiskView } from "./components/DeploymentRiskView";
import { IncidentCenterView } from "./components/IncidentCenterView";
import { Layout } from "./components/Layout";
import { LearningAnalyticsView } from "./components/LearningAnalyticsView";
import { MemoryExplorerView } from "./components/MemoryExplorerView";
import { OverviewView } from "./components/OverviewView";
import { RcaView } from "./components/RcaView";
import { api, getToken } from "./lib/api";
import { HealthStatus, NavPage, UserProfile } from "./types/api";

export default function App() {
  const [user, setUser] = React.useState<UserProfile | null>(null);
  const [health, setHealth] = React.useState<HealthStatus | null>(null);
  const [activePage, setActivePage] = React.useState<NavPage>("overview");
  const [searchQuery, setSearchQuery] = React.useState("");
  const [currentIncidentId, setCurrentIncidentId] = React.useState<string | null>(null);
  const [currentInvestigationId, setCurrentInvestigationId] = React.useState<string | null>(null);
  const [activeRoomId, setActiveRoomId] = React.useState<string | null>(null);
  const [memoryFocusCode, setMemoryFocusCode] = React.useState<string | null>(null);
  const [prefillScenario, setPrefillScenario] = React.useState<Record<string, any> | null>(null);
  const [notifications, setNotifications] = React.useState<string[]>([]);
  const [showSettings, setShowSettings] = React.useState(false);
  const [settingsMsg, setSettingsMsg] = React.useState<string | null>(null);
  const [bootError, setBootError] = React.useState<string | null>(null);
  const [authReady, setAuthReady] = React.useState(false);

  const refreshHealth = React.useCallback(async () => {
    try {
      const h = await api.health();
      setHealth(h);
    } catch {
      // ignore transient offline
    }
  }, []);

  const bootstrap = React.useCallback(async () => {
    try {
      const existingToken = getToken();
      if (existingToken) {
        try {
          const me = await api.me();
          setUser(me);
        } catch {
          const demo = await api.demoLogin();
          setUser(demo.user);
        }
      } else {
        const demo = await api.demoLogin();
        setUser(demo.user);
      }
      setBootError(null);
      await refreshHealth();
    } catch (err: any) {
      setBootError(err?.message || "Unable to connect to OpsRecall backend API");
    } finally {
      setAuthReady(true);
    }
  }, [refreshHealth]);

  React.useEffect(() => {
    bootstrap();
    const timer = setInterval(refreshHealth, 25000);
    return () => clearInterval(timer);
  }, [bootstrap, refreshHealth]);

  React.useEffect(() => {
    if (!bootError) return;
    const retryTimer = setInterval(bootstrap, 4000);
    return () => clearInterval(retryTimer);
  }, [bootError, bootstrap]);

  const addNotification = React.useCallback((msg: string) => {
    setNotifications((prev) => [msg, ...prev].slice(0, 12));
  }, []);

  const handleInvestigationStarted = (incidentId: string, investigationId: string, roomId: string) => {
    setCurrentIncidentId(incidentId);
    setCurrentInvestigationId(investigationId);
    setActiveRoomId(roomId);
    setActivePage("agent-room");
  };

  const handleOpenRca = (incidentId: string, investigationId?: string | null) => {
    setCurrentIncidentId(incidentId);
    if (investigationId) setCurrentInvestigationId(investigationId);
    setActivePage("rca");
  };

  const handleOpenCitation = (code: string) => {
    setMemoryFocusCode(code);
    setActivePage("memory");
  };

  const handleRunSimilarScenario = (diagnosis: Record<string, any>) => {
    setPrefillScenario({
      title: `Recurring: ${diagnosis.title}`,
      service: diagnosis.service,
      severity: diagnosis.severity || "high",
      description: `Follow-up incident exhibiting the same symptoms previously seen in ${diagnosis.incident_code}: ${diagnosis.likely_cause}`,
      deployment_changes: "",
      error_messages: "",
      log_evidence: "",
    });
    setActivePage("incidents");
  };

  const handleResetDemo = async () => {
    setSettingsMsg("Resetting demo organization and re-seeding Hindsight...");
    try {
      const res = await api.resetDemo(false);
      setSettingsMsg(`Demo reset complete: ${res.inserted} incidents, ${res.retained_in_hindsight} retained in Hindsight.`);
      addNotification("AcmeCloud demo workspace reset to seeded baseline.");
      await refreshHealth();
    } catch (err: any) {
      setSettingsMsg(`Reset error: ${err?.message}`);
    }
  };

  const handleRegisterAgents = async () => {
    setSettingsMsg("Registering & connecting 5 Band AI agents...");
    try {
      const res = await api.registerBandAgents();
      setSettingsMsg(`Band agents status: ${res.agents?.length || 5} agents ready.`);
      await refreshHealth();
    } catch (err: any) {
      setSettingsMsg(`Band registration error: ${err?.message}`);
    }
  };

  return (
    <Layout
      activePage={activePage}
      onNavigate={setActivePage}
      user={user}
      health={health}
      activeRoomId={activeRoomId}
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      notifications={notifications}
      onClearNotifications={() => setNotifications([])}
      onOpenSettings={() => {
        setSettingsMsg(null);
        setShowSettings(true);
      }}
    >
      {bootError && (
        <div className="max-w-3xl mx-auto mb-6 p-4 rounded-xl bg-rose-500/15 border border-rose-500/40 text-sm text-rose-200 flex flex-wrap items-center justify-between gap-3">
          <div>
            <strong>Backend Connection Error:</strong> {bootError} (retrying automatically every 4s)
          </div>
          <button
            onClick={bootstrap}
            className="px-3 py-1 rounded-lg bg-rose-500/25 hover:bg-rose-500/40 border border-rose-400/50 text-xs font-semibold text-white"
          >
            Retry Now
          </button>
        </div>
      )}

      {!authReady && !bootError && (
        <div className="max-w-3xl mx-auto mt-10 p-6 rounded-xl bg-slate-900/70 border border-slate-800 text-sm text-slate-300 text-center">
          Connecting to OpsRecall workspace...
        </div>
      )}

      {authReady && !bootError && (
        <>
          {activePage === "overview" && <OverviewView onNavigate={setActivePage} />}
          {activePage === "incidents" && (
            <IncidentCenterView
              health={health}
              searchQuery={searchQuery}
              prefillScenario={prefillScenario}
              onClearPrefill={() => setPrefillScenario(null)}
              onInvestigationStarted={handleInvestigationStarted}
              onOpenRca={handleOpenRca}
            />
          )}
          {activePage === "agent-room" && (
            <AgentRoomView
              investigationId={currentInvestigationId}
              onOpenRca={handleOpenRca}
              onRunSimilarScenario={handleRunSimilarScenario}
              onLearningNotice={addNotification}
            />
          )}
          {activePage === "memory" && (
            <MemoryExplorerView
              currentInvestigationId={currentInvestigationId}
              focusIncidentCode={memoryFocusCode}
              onClearFocus={() => setMemoryFocusCode(null)}
            />
          )}
          {activePage === "rca" && (
            <RcaView
              incidentId={currentIncidentId}
              investigationId={currentInvestigationId}
              onOpenIncidentCitation={handleOpenCitation}
              onLearningNotice={addNotification}
            />
          )}
          {activePage === "deployment-risk" && <DeploymentRiskView onOpenIncidentCitation={handleOpenCitation} />}
          {activePage === "learning" && <LearningAnalyticsView />}
          {activePage === "before-after" && <BeforeAfterView />}
          {activePage === "copilot" && (
            <CopilotView
              incidentId={currentIncidentId}
              onOpenIncidentCitation={handleOpenCitation}
            />
          )}
        </>
      )}

      {/* Settings & Demo Maintenance Modal */}
      {showSettings && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-2xl max-w-md w-full p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">Workspace Settings & Demo Controls</h3>
              <button onClick={() => setShowSettings(false)} className="text-slate-400 hover:text-white">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-xs text-slate-300 space-y-1.5">
              <div><strong>Organization:</strong> {user?.org_name}</div>
              <div><strong>Hindsight Bank:</strong> <code>{user?.hindsight_bank_id}</code></div>
              <div>
                <strong>Hindsight Status:</strong>{" "}
                {health?.hindsight?.connected ? (
                  <span className="text-emerald-300">Connected</span>
                ) : (
                  <span className="text-amber-300">
                    Offline (set <code>HINDSIGHT_API_LLM_API_KEY</code> in <code>.env</code> &amp; run <code>docker compose up -d hindsight</code>)
                  </span>
                )}
              </div>
              <div>
                <strong>Band AI Status:</strong>{" "}
                {health?.band?.connected ? (
                  <span className="text-emerald-300">5/5 Online</span>
                ) : health?.band?.configured ? (
                  <span className="text-amber-300">{health?.band?.agents_online_count ?? 0}/5 Online (click Register/Connect below)</span>
                ) : (
                  <span className="text-amber-300">
                    Key missing (set <code>BAND_USER_API_KEY</code> in <code>.env</code>)
                  </span>
                )}
              </div>
              <div>
                <strong>LLM Reasoning:</strong>{" "}
                {health?.llm?.configured ? (
                  <span className="text-emerald-300">{health.llm.provider}/{health.llm.model}</span>
                ) : (
                  <span className="text-amber-300">
                    Key missing (set <code>LLM_API_KEY</code> in <code>.env</code>)
                  </span>
                )}
              </div>
            </div>

            {settingsMsg && (
              <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-200">
                {settingsMsg}
              </div>
            )}

            <div className="flex flex-col gap-2">
              <button
                onClick={handleRegisterAgents}
                className="w-full py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white"
              >
                Register / Connect 5 Band AI Agents
              </button>
              <button
                onClick={handleResetDemo}
                className="w-full py-2 rounded-xl border border-amber-500/40 bg-amber-500/15 hover:bg-amber-500/25 text-xs font-semibold text-amber-200 flex items-center justify-center gap-1.5"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                Reset Demo Organization & Re-Seed
              </button>
            </div>
          </div>
        </div>
      )}
    </Layout>
  );
}
