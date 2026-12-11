import { useEffect, useState } from "react";
import type { TranscriptItem } from "../store/useScleraStore";

interface TranscriptLineProps {
  item: TranscriptItem;
  isLiveLine: boolean;
  onCommitEdit: (id: string, newText: string) => void;
}

export function TranscriptLine({
  item,
  isLiveLine,
  onCommitEdit,
}: TranscriptLineProps) {
  const [draft, setDraft] = useState(item.text);

  useEffect(() => {
    setDraft(item.text);
  }, [item.text]);

  const commit = () => {
    const trimmed = draft.trim();
    if (trimmed && trimmed !== item.text) {
      onCommitEdit(item.id, trimmed);
    } else {
      setDraft(item.text);
    }
  };

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "4px",
        padding: "8px 10px",
        borderRadius: "var(--radius-line)",
        background: isLiveLine
          ? "rgba(139, 92, 246, 0.14)"
          : "rgba(255, 255, 255, 0.03)",
        border: isLiveLine
          ? "1px solid rgba(167, 139, 250, 0.42)"
          : "1px solid transparent",
        transition: "border-color 160ms ease, background 160ms ease",
      }}
    >
      <span
        style={{
          fontSize: "10px",
          fontWeight: 600,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color:
            item.speaker === "sclera"
              ? "var(--accent-ice)"
              : "var(--accent-pink)",
        }}
      >
        {item.speaker === "sclera" ? "Sclera" : "You"}
        {isLiveLine ? " · live" : ""}
      </span>

      <div style={{ display: "flex", alignItems: "center", gap: "4px" }}>
        <textarea
          value={draft}
          rows={Math.max(1, Math.min(5, Math.ceil(draft.length / 34)))}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.blur();
            }
          }}
          aria-label={`${item.speaker === "sclera" ? "Sclera" : "Your"} transcript line`}
          style={{
            width: "100%",
            resize: "none",
            border: "none",
            outline: "none",
            background: "transparent",
            color: "var(--text-primary)",
            fontFamily: "var(--font-sans)",
            fontSize: "13px",
            lineHeight: 1.45,
            padding: 0,
            caretColor: "var(--accent-ice)",
          }}
        />
        {isLiveLine && (
          <span
            aria-hidden="true"
            style={{
              width: "2px",
              height: "14px",
              background: "var(--accent-ice)",
              borderRadius: "1px",
              flexShrink: 0,
            }}
          />
        )}
      </div>
    </div>
  );
}
