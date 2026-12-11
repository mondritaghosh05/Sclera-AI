import type { ScleraState } from "../store/useScleraStore";

interface StateLabelProps {
  orbState: ScleraState;
}

const LABELS: Record<ScleraState, string> = {
  idle: "",
  listening: "Listening",
  thinking: "Thinking",
  acting: "Acting",
  speaking: "Speaking",
};

export function StateLabel({ orbState }: StateLabelProps) {
  const text = LABELS[orbState];
  return (
    <div
      aria-live="polite"
      style={{
        marginTop: "18px",
        minHeight: "20px",
        fontSize: "12px",
        fontWeight: 500,
        letterSpacing: "0.08em",
        textTransform: "uppercase",
        color: orbState === "idle" ? "transparent" : "var(--text-secondary)",
        transition: "color 200ms ease",
        userSelect: "none",
      }}
    >
      {text || "Idle"}
    </div>
  );
}
