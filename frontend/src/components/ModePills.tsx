import type { ScleraMode } from "../store/useScleraStore";

interface ModePillsProps {
  mode: ScleraMode;
  onSelect: (mode: ScleraMode) => void;
}

const MODES: Array<{ id: ScleraMode; label: string }> = [
  { id: "learn", label: "Student Mode" },
  { id: "assist", label: "Professional Mode" },
];

export function ModePills({ mode, onSelect }: ModePillsProps) {
  return (
    <nav
      aria-label="Assistant mode"
      style={{
        position: "fixed",
        bottom: "28px",
        left: "50%",
        transform: "translateX(-50%)",
        zIndex: 10,
        display: "flex",
        alignItems: "center",
        gap: "12px",
      }}
    >
      {MODES.map((m) => {
        const selected = mode === m.id;
        return (
          <button
            key={m.id}
            type="button"
            className="glass-pill"
            aria-pressed={selected}
            onClick={() => onSelect(m.id)}
            style={{
              padding: "10px 20px",
              fontSize: "13px",
              fontWeight: selected ? 600 : 500,
              color: "var(--text-primary)",
              cursor: "pointer",
              background: selected ? "var(--mode-active-gradient)" : undefined,
              borderColor: selected ? "rgba(186, 230, 253, 0.45)" : undefined,
            }}
          >
            {m.label}
          </button>
        );
      })}
    </nav>
  );
}
