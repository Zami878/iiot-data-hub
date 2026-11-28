import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchHistory, type Metric, type MotorSummary } from "../lib/api";
import { PROTOCOL_LABEL, formatValue, motorName } from "../lib/format";
import { LineChart, type Band } from "./LineChart";

// ISO 10816 vibration severity zones for a medium-size machine (mm/s RMS).
const VIBRATION_BANDS: Band[] = [
  { from: 0, to: 2.8, label: "Good < 2.8", fill: "var(--zone-good)" },
  { from: 2.8, to: 4.5, label: "Acceptable", fill: "var(--zone-ok)" },
  { from: 4.5, to: 7.1, label: "Unsatisfactory", fill: "var(--zone-warn)" },
  { from: 7.1, to: 10, label: "Damage > 7.1 (ISO 10816)", fill: "var(--zone-bad)" },
];

function useHistory(deviceId: string, metric: Metric, minutes: number) {
  return useQuery({
    queryKey: ["history", deviceId, metric, minutes],
    queryFn: ({ signal }) => fetchHistory(deviceId, metric, minutes, signal),
    refetchInterval: 10_000,
    placeholderData: keepPreviousData, // keep the old chart while the new range loads: no flash
  });
}

export function MotorDetail({ motor, minutes }: { motor: MotorSummary; minutes: number }) {
  const id = motor.device_id;
  const vibration = useHistory(id, "vibration", minutes);
  const temperature = useHistory(id, "temperature", minutes);
  const current = useHistory(id, "current", minutes);
  const protocol = motor.values[0]?.source_protocol;
  const rangeLabel = minutes >= 60 ? `${minutes / 60} h` : `${minutes} min`;

  return (
    <section className="card card-body detail-charts" aria-labelledby="detail-heading">
      <div className="chart-head">
        <h2 id="detail-heading" style={{ fontSize: 15, fontWeight: 600 }}>
          {motorName(id)} <span className="muted" style={{ fontWeight: 400 }}>· {protocol ? PROTOCOL_LABEL[protocol] : ""}</span>
        </h2>
        <span className="muted" style={{ fontSize: 12 }}>Last {rangeLabel}</span>
      </div>
      <LineChart
        title="Vibration RMS"
        unit="mm/s"
        points={vibration.data?.points ?? []}
        format={(v) => formatValue("vibration", v)}
        domain={[0, 10]}
        ticks={[0, 2.8, 4.5, 7.1, 10]}
        bands={VIBRATION_BANDS}
        loading={vibration.isFetching && vibration.isPlaceholderData}
      />
      <div className="mini-grid">
        <LineChart
          title="Temperature"
          unit="°C"
          points={temperature.data?.points ?? []}
          format={(v) => formatValue("temperature", v)}
          height={90}
          loading={temperature.isFetching && temperature.isPlaceholderData}
        />
        <LineChart
          title="Current"
          unit="A"
          points={current.data?.points ?? []}
          format={(v) => formatValue("current", v)}
          height={90}
          loading={current.isFetching && current.isPlaceholderData}
        />
      </div>
    </section>
  );
}
