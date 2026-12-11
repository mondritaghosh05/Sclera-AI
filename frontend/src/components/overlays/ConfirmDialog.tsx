import type { PendingConfirmItem } from "../../store/useScleraStore";

interface ConfirmDialogProps {
  pending: PendingConfirmItem | null;
  onRespond: (confirmationId: string, approved: boolean) => void;
}

export function ConfirmDialog({ pending, onRespond }: ConfirmDialogProps) {
  if (!pending) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Confirm browser action"
      className="glass-surface"
      style={{
        position: "fixed",
        bottom: "92px",
        left: "50%",
        transform: "translateX(-50%)",
        width: "min(420px, calc(100vw - 32px))",
        borderRadius: "var(--radius-panel)",
        padding: "18px 20px",
        zIndex: 20,
        borderColor: "rgba(186, 230, 253, 0.4)",
      }}
    >
      <div
        style={{
          fontSize: "11px",
          fontWeight: 600,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--accent-ice)",
          marginBottom: "6px",
        }}
      >
        Confirmation Required
      </div>
      <div
        style={{
          fontSize: "14px",
          lineHeight: 1.5,
          color: "var(--text-primary)",
          marginBottom: "14px",
        }}
      >
        {pending.summary}
      </div>
      <div style={{ display: "flex", justifyContent: "flex-end", gap: "10px" }}>
        <button
          type="button"
          className="glass-pill"
          onClick={() => onRespond(pending.confirmationId, false)}
          style={{
            padding: "8px 16px",
            fontSize: "13px",
            color: "#fda4af",
            cursor: "pointer",
          }}
        >
          Cancel
        </button>
        <button
          type="button"
          className="glass-pill"
          onClick={() => onRespond(pending.confirmationId, true)}
          style={{
            padding: "8px 18px",
            fontSize: "13px",
            fontWeight: 600,
            color: "var(--text-primary)",
            background: "var(--mode-active-gradient)",
            cursor: "pointer",
          }}
        >
          Confirm
        </button>
      </div>
    </div>
  );
}
