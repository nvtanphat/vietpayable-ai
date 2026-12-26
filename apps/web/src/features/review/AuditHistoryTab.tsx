import type { AuditEvent } from "../../api";
import { ACTION_VI } from "../../labels";

interface Props {
  events: AuditEvent[];
}

export function AuditHistoryTab({ events }: Props) {
  return (
    <div className="tab-body">
      <ul className="audit-list">
        {events.length === 0 ? (
          <li style={{ color: "var(--muted)" }}>Chưa có lịch sử thao tác.</li>
        ) : (
          events.map((ev) => (
            <li key={ev.id}>
              <strong>{ACTION_VI[ev.action] ?? ev.action}</strong> — {ev.actor}{" "}
              <span style={{ color: "var(--muted)" }}>({ev.created_at})</span>
              {ev.reason ? <div>{ev.reason}</div> : null}
            </li>
          ))
        )}
      </ul>
    </div>
  );
}
