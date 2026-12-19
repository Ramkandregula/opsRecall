import { HealthStatus, IncidentItem, InvestigationDetail, UserProfile } from "../types/api";

const API_BASE = (
  import.meta.env.VITE_API_BASE_URL || (import.meta.env.DEV ? "/api" : "http://localhost:8000")
).replace(/\/$/, "");
const TOKEN_KEY = "opsrecall_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const resp = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        detail = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // ignore json parse error
    }
    throw new Error(detail);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  baseUrl: API_BASE,
  health: () => apiFetch<HealthStatus>("/health"),
  demoLogin: async () => {
    const res = await apiFetch<{ access_token: string; user: UserProfile }>("/auth/demo-login", {
      method: "POST",
    });
    setToken(res.access_token);
    return res;
  },
  login: async (email: string, password: string) => {
    const res = await apiFetch<{ access_token: string; user: UserProfile }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setToken(res.access_token);
    return res;
  },
  register: async (org_name: string, name: string, email: string, password: string) => {
    const res = await apiFetch<{ access_token: string; user: UserProfile }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ org_name, name, email, password }),
    });
    setToken(res.access_token);
    return res;
  },
  me: () => apiFetch<UserProfile>("/auth/me"),

  listIncidents: (params?: { status?: string; service?: string; data_origin?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.service) qs.set("service", params.service);
    if (params?.data_origin) qs.set("data_origin", params.data_origin);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<IncidentItem[]>(`/incidents${suffix}`);
  },
  getIncident: (id: string) => apiFetch<any>(`/incidents/${encodeURIComponent(id)}`),
  createIncident: (payload: Record<string, any>) =>
    apiFetch<IncidentItem>("/incidents", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  investigateIncident: (id: string, wait = false) =>
    apiFetch<{
      investigation_id: string;
      incident_id: string;
      incident_code: string;
      band_room_id: string;
      status: string;
      match_outcome?: string;
    }>(`/incidents/${encodeURIComponent(id)}/investigate?wait=${wait}`, {
      method: "POST",
    }),
  ingestWebhookAlert: (
    payload: Record<string, any>,
    source: "auto" | "alertmanager" | "pagerduty" | "datadog" | "generic" = "auto",
    autoInvestigate = true
  ) =>
    apiFetch<{
      accepted: boolean;
      detected_source: string;
      incident: IncidentItem;
      investigation_started: boolean;
      investigation_status: string;
      investigation_id?: string | null;
      band_room_id?: string | null;
      band_error?: string | null;
    }>(`/incidents/webhooks/alert?source=${source}&auto_investigate=${autoInvestigate}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getInvestigation: (id: string) => apiFetch<InvestigationDetail>(`/investigations/${encodeURIComponent(id)}`),
  submitFeedback: (investigationId: string, payload: Record<string, any>) =>
    apiFetch<any>(`/investigations/${encodeURIComponent(investigationId)}/feedback`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  generatePostmortem: (incidentId: string) =>
    apiFetch<any>(`/incidents/${encodeURIComponent(incidentId)}/postmortem`, {
      method: "POST",
    }),

  getMemoryRecords: (params?: { service?: string; data_origin?: string }) => {
    const qs = new URLSearchParams();
    if (params?.service) qs.set("service", params.service);
    if (params?.data_origin) qs.set("data_origin", params.data_origin);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<any>(`/memory/records${suffix}`);
  },
  recallMemory: (query: string, budget: "low" | "mid" | "high" = "mid") =>
    apiFetch<any>("/memory/recall", {
      method: "POST",
      body: JSON.stringify({ query, budget }),
    }),
  reflectMemory: (query: string, budget: "low" | "mid" | "high" = "low") =>
    apiFetch<any>("/memory/reflect", {
      method: "POST",
      body: JSON.stringify({ query, budget }),
    }),

  listPatterns: () => apiFetch<any[]>("/patterns"),
  detectPatterns: () => apiFetch<any>("/patterns/detect", { method: "POST" }),

  listDeployments: () => apiFetch<any[]>("/deployments"),
  assessDeployment: (payload: { service: string; change_description: string; version: string }) =>
    apiFetch<any>("/deployments/assess", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getOverviewAnalytics: () => apiFetch<any>("/analytics/overview"),
  getLearningAnalytics: () => apiFetch<any>("/analytics/learning"),

  runBeforeAfter: (payload: Record<string, any>) =>
    apiFetch<any>("/demo/before-after", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  copilotChat: (payload: { message: string; incident_id?: string | null; conversation_id?: string | null }) =>
    apiFetch<any>("/copilot/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getCopilotConversation: (conversationId: string) =>
    apiFetch<any>(`/copilot/conversations/${encodeURIComponent(conversationId)}`),

  getAgentsStatus: () => apiFetch<any>("/agents/status"),
  registerBandAgents: () => apiFetch<any>("/agents/register", { method: "POST" }),
  seedDemo: (skipHindsight = false) =>
    apiFetch<any>(`/admin/seed?skip_hindsight=${skipHindsight}`, { method: "POST" }),
  resetDemo: (skipHindsight = false) =>
    apiFetch<any>(`/admin/reset-demo?skip_hindsight=${skipHindsight}`, { method: "POST" }),
};

export function subscribeInvestigationEvents(
  investigationId: string,
  onEvent: (evt: any) => void,
  onDone: () => void,
  onError: (err: any) => void
): () => void {
  const token = getToken() || "";
  const url = `${API_BASE}/investigations/${encodeURIComponent(investigationId)}/events?token=${encodeURIComponent(token)}`;
  const es = new EventSource(url);

  es.addEventListener("agent_event", (msg) => {
    try {
      onEvent(JSON.parse((msg as MessageEvent).data));
    } catch {
      // ignore parse failure
    }
  });
  es.addEventListener("done", () => {
    es.close();
    onDone();
  });
  es.onerror = (err) => {
    es.close();
    onError(err);
  };
  return () => es.close();
}
