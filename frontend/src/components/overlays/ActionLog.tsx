import type { ActionLogItem } from "../../store/useScleraStore";

interface ActionLogProps {
  items: ActionLogItem[];
  isActing: boolean;
  killSwitchActive: boolean;
  onKillSwitch: (reset?: boolean) => void;
}

const STATUS_COLOR: Record<ActionLogItem["status"], string> = {
  running: "#93c5fd",
  completed: "#86efac",
  blocked: "#fda4af",
  failed: "#fca5a5",
  cancelled: "#fcd34d",
};

export function ActionLog({
  items,
  isActing,
  killSwitchActive,
  onKillSwitch,
}: ActionLogProps) {
  if (items.length === 0 && !isActing && !killSwitchActive) {
    return null;
  }

  return (
    <aside
      className="glass-surface"
      aria-label="Sclera computer action log"
      style={{
        position: "fixed",
        top: "72px",
        right: "28px",
        width: "300px",
        maxHeight: "340px",
        borderRadius: "var(--radius-panel)",
        zIndex: 9,
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          padding: "10px 14px",
          borderBottom: "1px solid var(--glass-border)",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "8px",
        }}
      >
        <span
          style={{
            fontSize: "11px",
            fontWeight: 600,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: isActing ? "var(--accent-ice)" : "var(--text-secondary)",
          }}
        >
          {killSwitchActive
            ? "Actions Halted"
            : isActing
              ? "Sclera is acting..."
              : "Action Log"}
        </span>

        {killSwitchActive ? (
          <button
            type="button"
            className="glass-pill"
            onClick={() => onKillSwitch(true)}
            style={{
              padding: "4px 10px",
              fontSize: "11px",
              color: "#86efac",
              cursor: "pointer",
            }}
          >
            Resume
          </button>
        ) : (
          <button
            type="button"
            className="glass-pill"
            onClick={() => onKillSwitch(false)}
            style={{
              padding: "4px 10px",
              fontSize: "11px",
              color: "#fda4af",
              borderColor: "rgba(253, 164, 175, 0.35)",
              cursor: "pointer",
            }}
          >
            Stop
          </button>
        )}
      </div>

      <div
        style={{
          overflowY: "auto",
          padding: "10px 12px",
          display: "flex",
          flexDirection: "column",
          gap: "8px",
        }}
      >
        {items.map((item) => (
          <div
            key={item.id}
            style={{
              fontSize: "12px",
              lineHeight: 1.4,
              padding: "6px 8px",
              borderRadius: "10px",
              background: "rgba(255, 255, 255, 0.03)",
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: "10px",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                color: STATUS_COLOR[item.status],
                marginBottom: "2px",
              }}
            >
              <span>{item.tool} · {item.status}</span>
              <span style={{ color: "var(--text-muted)" }}>{item.timestamp}</span>
            </div>
            <div style={{ color: "var(--text-primary)" }}>{item.summary}</div>
          </div>
        ))}
      </div>
    </aside>
  );
}
