import type { MotorSummary, Prediction } from "./api";
import { formatRul, motorName, motorStatus, sortMotors } from "./format";

const value = (quality: "good" | "stale" = "good") => ({
  metric: "load" as const, value: 60, unit: "percent", quality, source_protocol: "mqtt" as const, ts: "2026-11-29T10:00:00Z", age_s: 1,
});

const prediction = (over: Partial<Prediction>): Prediction => ({
  device_id: "motor-1", ts: "2026-11-29T10:00:00Z", age_s: 5, model_version: "v1", anomaly_score: 0.1,
  fault_class: "none", fault_probability: 0.95, severity: "none", severity_level: 0, rul_hours: null,
  health_score: 95, explanation: "", top_factors: [], ...over,
});

const motor = (id: string, p: Prediction | null, quality: "good" | "stale" = "good"): MotorSummary => ({
  device_id: id, values: [value(quality)], prediction: p,
});

describe("motorStatus", () => {
  it("is healthy without a fault and with good health", () => {
    expect(motorStatus(motor("motor-1", prediction({})))).toBe("healthy");
  });
  it("needs attention for any predicted fault", () => {
    expect(motorStatus(motor("motor-1", prediction({ fault_class: "overheating", severity: "low", health_score: 80 })))).toBe("watch");
  });
  it("is critical for high severity or low health", () => {
    expect(motorStatus(motor("motor-1", prediction({ fault_class: "bearing_wear", severity: "high", health_score: 60 })))).toBe("critical");
    expect(motorStatus(motor("motor-1", prediction({ health_score: 40 })))).toBe("critical");
  });
  it("is offline when no value is fresh, and pending without a recent prediction", () => {
    expect(motorStatus(motor("motor-1", prediction({}), "stale"))).toBe("offline");
    expect(motorStatus(motor("motor-1", null))).toBe("pending");
    expect(motorStatus(motor("motor-1", prediction({ age_s: 600 })))).toBe("pending");
  });
});

describe("formatting", () => {
  it("formats time to failure for people, not machines", () => {
    expect(formatRul(null)).toBe("—");
    expect(formatRul(0.004)).toBe("1 min");
    expect(formatRul(0.75)).toBe("45 min");
    expect(formatRul(3.42)).toBe("3.4 h");
    expect(formatRul(72)).toBe("3.0 days");
  });
  it("names motors", () => {
    expect(motorName("motor-12")).toBe("Motor 12");
    expect(motorName("pump-a")).toBe("pump-a");
  });
  it("sorts worst first, then by number", () => {
    const sorted = sortMotors([
      motor("motor-10", prediction({})),
      motor("motor-2", prediction({ health_score: 30 })),
      motor("motor-9", prediction({})),
    ]);
    expect(sorted.map((m) => m.device_id)).toEqual(["motor-2", "motor-9", "motor-10"]);
  });
});
