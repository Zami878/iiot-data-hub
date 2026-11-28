import { STATUS_LABEL, type Status } from "../lib/format";

/** Status = coloured dot + words. Colour is never the only signal. */
export function StatusBadge({ status }: { status: Status }) {
  return (
    <span className="status" data-status={status}>
      <span className="status-dot" aria-hidden="true" />
      {STATUS_LABEL[status]}
    </span>
  );
}
