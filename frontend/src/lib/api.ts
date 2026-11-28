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
  model: string;
  stop_reason: string;
}

/** Ask the assistant. Errors carry the API's own message (e.g. "not configured"). */
export async function askAssistant(message: string, history: ChatTurn[]): Promise<ChatReply> {
  const response = await fetch("/api/v1/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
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
