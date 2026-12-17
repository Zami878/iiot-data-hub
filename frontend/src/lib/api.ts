// Types mirror the API gateway's response models (services/api-gateway/.../models.py).

export type Metric = "temperature" | "vibration" | "current" | "speed" | "load";
export type Quality = "good" | "stale" | "bad";
export type Protocol = "mqtt" | "modbus" | "opcua";
export type FaultClass = "none" | "bearing_wear" | "overheating" | "imbalance" | "electrical";
export type Severity = "none" | "low" | "medium" | "high";

export interface LatestValue {
  metric: Metric;
  value: number;
  unit: string;
  quality: Quality;
  source_protocol: Protocol;
  ts: string;
  age_s: number;
}

export interface Factor {
  feature: string;
  label: string;
  value: number;
  impact: number;
}

export interface Prediction {
  device_id: string;
  ts: string;
  age_s: number;
  model_version: string;
  anomaly_score: number;
  fault_class: FaultClass;
  fault_probability: number;
  severity: Severity;
  severity_level: number;
  rul_hours: number | null;
  health_score: number;
  explanation: string;
  top_factors: Factor[];
}

export interface MotorSummary {
  device_id: string;
  values: LatestValue[];
  prediction: Prediction | null;
}

export interface Overview {
  motors: MotorSummary[];
}

export interface HistoryPoint {
  t: string;
  v: number;
}

export interface History {
  device_id: string;
  metric: Metric;
  minutes: number;
  bin_s: number;
  points: HistoryPoint[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** Sent with every request that changes something; other websites can't add it (ADR-016). */
export const CSRF_HEADERS = { "X-IIoT-CSRF": "1" };

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new ApiError(response.status, `${path} answered ${response.status}`);
  }
  return (await response.json()) as T;
}

export const fetchOverview = (signal?: AbortSignal) => getJson<Overview>("/api/v1/overview", signal);

export const fetchHistory = (deviceId: string, metric: Metric, minutes: number, signal?: AbortSignal) =>
  getJson<History>(
    `/api/v1/motors/${encodeURIComponent(deviceId)}/history?metric=${metric}&minutes=${minutes}`,
    signal,
  );

export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}

export interface ToolCall {
  name: string;
  input: Record<string, unknown>;
  ok: boolean;
  ms: number;
}

export interface ChatReply {
  request_id: string;
  answer: string;
  tool_calls: ToolCall[];
  proposals: ProposalSummary[];
  model: string;
  stop_reason: string;
}

/** Ask the assistant. Errors carry the API's own message (e.g. "not configured"). */
export async function askAssistant(message: string, history: ChatTurn[]): Promise<ChatReply> {
  const response = await fetch("/api/v1/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json", ...CSRF_HEADERS },
    body: JSON.stringify({ message, history }),
  });
  if (!response.ok) {
    let detail = `The assistant answered ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* not JSON: keep the generic message */
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as ChatReply;
}

export type Urgency = "none" | "low" | "medium" | "high" | "urgent";

export interface PrescribedPart {
  sku: string;
  name: string;
  qty: number;
  in_stock: number;
  available: boolean;
  lead_time_days: number;
}

export interface Prescription {
  motor_id: string;
  rule_version: string;
  fault: string;
  urgency: Urgency;
  act_within_hours: number | null;
  actions: string[];
  parts: PrescribedPart[];
  all_parts_available: boolean;
  downtime_hours: number;
  skill: string | null;
  basis: string;
}

export interface Ticket {
  id: string;
  motor_id: string;
  title: string;
  description: string;
  priority: "low" | "medium" | "high" | "urgent";
  status: "open" | "scheduled" | "in_progress" | "done" | "cancelled";
  created_at: string;
  created_by: string;
  scheduled_start: string | null;
  parts: { sku: string; qty: number }[];
}

export interface Part {
  sku: string;
  name: string;
  stock: number;
  lead_time_days: number;
}

export interface ProposalSummary {
  id: string;
  tool: string;
  arguments: Record<string, unknown>;
}

export interface Proposal extends ProposalSummary {
  question: string;
  status: "pending" | "approved" | "rejected" | "expired" | "failed";
  result: string | null;
  created_at: number;
  expires_in_s: number;
}

export const fetchPrescription = (deviceId: string, signal?: AbortSignal) =>
  getJson<Prescription>(`/api/v1/motors/${encodeURIComponent(deviceId)}/prescription`, signal);
export const fetchTickets = (signal?: AbortSignal) => getJson<Ticket[]>("/api/v1/tickets", signal);
export const fetchParts = (signal?: AbortSignal) => getJson<Part[]>("/api/v1/parts", signal);
export const fetchProposals = (signal?: AbortSignal) => getJson<Proposal[]>("/api/v1/agent/proposals", signal);

export async function decideProposal(id: string, decision: "approve" | "reject"): Promise<Proposal> {
  const response = await fetch(`/api/v1/agent/proposals/${encodeURIComponent(id)}/${decision}`, { method: "POST", headers: CSRF_HEADERS });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new ApiError(response.status, body.detail ?? `Decision failed (${response.status})`);
  }
  return (await response.json()) as Proposal;
}

export type DefectClass = "ok" | "scratch" | "spot" | "crack";

export interface InspectionRecord {
  id: string;
  ts: string;
  source: "camera" | "upload";
  verdict: "pass" | "fail";
  defect: DefectClass;
  confidence: number;
  bbox: [number, number, number, number] | null;
  probabilities: Record<DefectClass, number>;
  truth: DefectClass | null;
}

export interface VisionStats {
  inspected: number;
  failed: number;
  defects: Partial<Record<DefectClass, number>>;
  agreement_with_simulator: number | null;
  window: string;
  model_version: string;
}

export const fetchInspections = (signal?: AbortSignal) =>
  getJson<InspectionRecord[]>("/api/v1/vision/inspections?limit=24", signal);
export const fetchVisionStats = (signal?: AbortSignal) => getJson<VisionStats>("/api/v1/vision/stats", signal);
export const imageUrl = (id: string) => `/api/v1/vision/images/${encodeURIComponent(id)}.png`;

export async function inspectUpload(file: File): Promise<InspectionRecord> {
  const response = await fetch("/api/v1/vision/inspect", {
    method: "POST",
    headers: { "Content-Type": "image/png", ...CSRF_HEADERS },
    body: file,
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new ApiError(response.status, body.detail ?? `Upload failed (${response.status})`);
  }
  return (await response.json()) as InspectionRecord;
}

export type Role = "operator" | "maintenance" | "admin";

export interface Me {
  username: string;
  role: Role;
}

export const fetchMe = (signal?: AbortSignal) => getJson<Me>("/api/v1/auth/me", signal);

export async function signIn(username: string, password: string): Promise<Me> {
  const response = await fetch("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new ApiError(response.status, body.detail ?? `Sign-in failed (${response.status})`);
  }
  return (await response.json()) as Me;
}

export async function signOut(): Promise<void> {
  await fetch("/api/v1/auth/logout", { method: "POST", headers: CSRF_HEADERS });
}

export const canApprove = (role: Role | undefined) => role === "maintenance" || role === "admin";

/** One fault episode: consecutive fault predictions for a motor (gateway alerts.py). */
export interface AlertEpisode {
  device_id: string;
  fault_class: FaultClass;
  peak_severity: Severity;
  min_health: number;
  started: string;
  last_seen: string;
  ongoing: boolean;
  predictions: number;
}

export const fetchAlerts = (hours: number, signal?: AbortSignal) =>
  getJson<AlertEpisode[]>(`/api/v1/alerts?hours=${hours}`, signal);

export interface DeviceLayerStats {
  written: number;
  pending: number;
  dropped: number;
  rejected: number;
  republished_batches: number;
  clock_corrected: number;
  clock_skewed_devices: string[];
  republish_dropped: number;
  modbus_poll_errors: number;
  last_write_ok: boolean;
  devices_online: Record<string, boolean>;
}

export interface FeatureStats {
  batches: number;
  rejected: number;
  clock_resets: number;
  dropped_late: number;
  feature_vectors: number;
  devices: string[];
  written: number;
  pending: number;
}

/** Edge counters; a section is null when that service is unreachable. */
export interface EdgeStats {
  device_layer: DeviceLayerStats | null;
  feature_service: FeatureStats | null;
}

export const fetchEdge = (signal?: AbortSignal) => getJson<EdgeStats>("/api/v1/edge", signal);
