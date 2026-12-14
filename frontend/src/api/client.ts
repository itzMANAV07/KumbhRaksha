/**
 * Typed fetch wrappers for KumbhRaksha backend API.
 * Configured via VITE_API_URL for production deployments (e.g. Vercel),
 * falling back to local dev server only when running in development mode.
 */
export const BASE = (import.meta.env.VITE_API_URL as string)?.replace(/\/+$/, "") ||
  (import.meta.env.DEV ? "http://localhost:8000" : "");

export class ApiError extends Error {
  status: number;

  constructor(method: string, path: string, status: number) {
    super(`${method} ${path} -> ${status}`);
    this.status = status;
  }
}

export interface ZoneState {
  zone_id: string;
  count: number;
  density: number;
  level: "green" | "yellow" | "orange" | "red";
  forecast_minutes: number | null;
  divert_to: string | null;
  data_source?: "sim" | "live";
  updated_at: string;
}

export interface ZoneResponse {
  id: string;
  name: string;
  area_m2: number;
  capacity_assumed: number;
  adjacency: string[];
  geometry: GeoJSON.Geometry;
  count?: number;
  density?: number;
  level?: string;
  forecast_minutes?: number | null;
  divert_to?: string | null;
  data_source?: "sim" | "live" | null;
}

export interface ChatRequest {
  chat_id: string;
  text: string;
  language?: string;
  lat?: number;
  lon?: number;
}

export interface ChatResponse {
  text: string;
  buttons?: string[];
}

export interface SOSRequest {
  chat_id: string;
  lat: number;
  lon: number;
}

export interface SOSResponse {
  incident_id: number | null;
  reply: string;
}

export interface FacilityOption {
  id: string;
  name: string;
  type: string;
  lat: number;
  lon: number;
  zone_id?: string | null;
  demo: boolean;
}

export interface ReportRequest {
  type: "lost" | "found";
  reporter_chat_id: string;
  name?: string;
  age?: number;
  gender?: "male" | "female" | "other" | "unknown";
  height_band?: "child_small" | "child" | "teen" | "adult";
  language_spoken?: string;
  distinguishing_marks?: string;
  clothing_color?: string;
  clothing_garment?: string;
  zone_id?: string;
  contact_phone?: string;
}

export interface ReportResponse {
  report_id: number;
  claim_token: string;
}

export interface MatchResult {
  found_report_id: number;
  score: number;
  score_breakdown: Record<string, number>;
  name?: string;
  age?: number;
  gender?: string;
  height_band?: string;
  language_spoken?: string;
  distinguishing_marks?: string;
  clothing_color?: string;
  clothing_garment?: string;
  zone_id?: string;
  reported_at: string;
}

export interface MatchCandidate {
  id: number;
  lost_id: number;
  found_id: number;
  score: number;
  status: "pending" | "confirmed" | "rejected";
  created_at: string;
  lost_name?: string | null;
  found_name?: string | null;
  lost_zone_id?: string | null;
  found_zone_id?: string | null;
}

export interface OperatorIncident {
  id: number;
  chat_ref: string;
  lat?: number | null;
  lon?: number | null;
  nearest_facility_id?: string | null;
  status: string;
  created_at: string;
}

export interface IncidentSummaryResponse {
  zones: Array<{
    zone_id: string | null;
    open: number;
    acknowledged: number;
    resolved: number;
    cancelled: number;
    total: number;
  }>;
  by_status: Record<string, number>;
  total: number;
}

export interface AppConfig {
  demo_mode: boolean;
}

// ── HTTP helpers ────────────────────────────────────────────────────────────

function opHeaders(operatorKey?: string): Record<string, string> {
  return operatorKey ? { "X-Operator-Key": operatorKey } : {};
}

async function get<T>(path: string, headers?: Record<string, string>): Promise<T> {
  const res = await fetch(`${BASE}${path}`, headers ? { headers } : undefined);
  if (!res.ok) throw new ApiError("GET", path, res.status);
  return res.json();
}

async function post<T>(path: string, body: unknown, headers?: Record<string, string>): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(headers ?? {}) },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError("POST", path, res.status);
  return res.json();
}

async function patch<T>(path: string, body: unknown, headers?: Record<string, string>): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", ...(headers ?? {}) },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError("PATCH", path, res.status);
  return res.json();
}

// ── API functions ───────────────────────────────────────────────────────────

export const api = {
  getConfig: () => get<AppConfig>("/config"),

  getZones: () => get<ZoneResponse[]>("/zones"),
  getZone: (id: string) => get<ZoneResponse>(`/zones/${id}`),
  getZoneAt: (lat: number, lon: number) =>
    get<ZoneResponse>(`/zones/at?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`),

  sendChat: (req: ChatRequest) => post<ChatResponse>("/chat", req),

  triggerSOS: (req: SOSRequest) => post<SOSResponse>("/sos", req),
  getFacilities: () => get<FacilityOption[]>("/facilities"),

  submitReport: (req: ReportRequest) => post<ReportResponse>("/report", req),
  getMatches: (reportId: number, claimToken: string) =>
    get<MatchResult[]>(`/matches/${reportId}`, { "X-Claim-Token": claimToken }),

  getIncidentsSummary: () => get<IncidentSummaryResponse>("/incidents/summary"),

  getIncidents: (operatorKey: string) =>
    get<OperatorIncident[]>("/incidents", opHeaders(operatorKey)),
  updateIncidentStatus: (
    incidentId: number,
    status: "acknowledged" | "resolved" | "cancelled",
    operatorKey: string
  ) =>
    patch<{ ok: boolean; status: string }>(
      `/incidents/${incidentId}`,
      { status },
      opHeaders(operatorKey)
    ),

  getMatchCandidates: (operatorKey: string) =>
    get<MatchCandidate[]>("/matches/candidates", opHeaders(operatorKey)),
  confirmMatch: (
    foundReportId: number,
    lostReportId: number,
    operatorKey: string,
    note?: string
  ) =>
    post<{ ok: boolean }>(
      `/matches/${foundReportId}/confirm`,
      { lost_report_id: lostReportId, ...(note ? { note } : {}) },
      opHeaders(operatorKey)
    ),

  setScenario: (scenario: string, operatorKey?: string) =>
    post<{ ok: boolean; scenario: string }>(
      "/sim/scenario",
      { scenario },
      opHeaders(operatorKey)
    ),
  resetSim: (operatorKey?: string) =>
    post<{ ok: boolean }>("/sim/reset", {}, opHeaders(operatorKey)),
};
