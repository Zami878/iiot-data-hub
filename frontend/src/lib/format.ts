import type { FaultClass, LatestValue, Metric, MotorSummary, Protocol } from "./api";

export type Status = "healthy" | "watch" | "critical" | "offline" | "pending";

export const STATUS_LABEL: Record<Status, string> = {
  healthy: "Healthy",
  watch: "Watch",
  critical: "Act now",
  offline: "No data",
  pending: "Waiting for model",
};

export const PROTOCOL_LABEL: Record<Protocol, string> = {
  mqtt: "MQTT",
  modbus: "Modbus TCP",
  opcua: "OPC UA",
};

export const FAULT_LABEL: Record<FaultClass, string> = {
  none: "No fault detected",
  bearing_wear: "Bearing wear",
  overheating: "Overheating",
  imbalance: "Imbalance",
  electrical: "Electrical fault",
};

// Rule-based next steps until the prescription engine (M4) replaces them.
export const NEXT_STEP: Record<FaultClass, string> = {
  none: "No action needed.",
  bearing_wear: "Inspect the drive-end bearing; plan a bearing replacement.",
  overheating: "Check the cooling fan, air intake and load.",
  imbalance: "Check the coupling, mounting bolts and rotor balance.",
  electrical: "Have an electrician check the windings and supply.",
};

/** "motor-2" -> "Motor 2" */
export function motorName(deviceId: string): string {
  const m = /^motor-(\d+)$/.exec(deviceId);
  return m ? `Motor ${m[1]}` : deviceId;
}

export function valueOf(values: LatestValue[], metric: Metric): LatestValue | undefined {
  return values.find((v) => v.metric === metric);
}

/**
 * Status from data freshness and the latest prediction:
 * - offline: no values, or every value is stale/bad
 * - pending: data flows but no prediction yet (the first window needs about 30 s)
 * - critical: health below 50, or a fault predicted at high severity
 * - watch: any fault predicted, or health below 70
 * - healthy: otherwise
 */
export function motorStatus(motor: MotorSummary): Status {
  const fresh = motor.values.some((v) => v.quality === "good");
  if (!fresh) return "offline";
  const p = motor.prediction;
  if (!p || p.age_s > 120) return "pending";
  if (p.health_score < 50 || (p.fault_class !== "none" && p.severity === "high")) return "critical";
  if (p.fault_class !== "none" || p.health_score < 70) return "watch";
  return "healthy";
}

/** Hours -> "45 min" / "3.4 h" / "2.1 days"; null -> "—" */
export function formatRul(hours: number | null | undefined): string {
  if (hours === null || hours === undefined) return "—";
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`;
  if (hours < 48) return `${hours.toFixed(1)} h`;
  return `${(hours / 24).toFixed(1)} days`;
}

export function formatValue(metric: Metric, value: number): string {
  const digits: Record<Metric, number> = { temperature: 1, vibration: 2, current: 1, speed: 0, load: 0 };
  return value.toFixed(digits[metric]);
}

export function formatAge(seconds: number): string {
  if (seconds < 1.5) return "just now";
  if (seconds < 90) return `${Math.round(seconds)} s ago`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.round(seconds / 3600)} h ago`;
}

export function formatClock(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

const ORDER: Record<Status, number> = { critical: 0, watch: 1, offline: 2, pending: 3, healthy: 4 };

/** Worst first, then by name, so the motor that needs attention is always on top. */
export function sortMotors(motors: MotorSummary[]): MotorSummary[] {
  return [...motors].sort(
    (a, b) =>
      ORDER[motorStatus(a)] - ORDER[motorStatus(b)] ||
      a.device_id.localeCompare(b.device_id, undefined, { numeric: true }),
  );
}

/** Seconds -> "45 s" / "12 min" / "3.4 h" */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}
