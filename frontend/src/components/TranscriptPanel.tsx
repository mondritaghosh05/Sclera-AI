import { useEffect, useRef } from "react";
import type { TranscriptItem } from "../store/useScleraStore";
import { TranscriptLine } from "./TranscriptLine";

interface TranscriptPanelProps {
  items: TranscriptItem[];
  drawerOpen: boolean;
  onToggleDrawer: () => void;
  onEditLine: (id: string, newText: string) => void;
}

export function TranscriptPanel({
  items,
  drawerOpen,
  onToggleDrawer,
  onEditLine,
}: TranscriptPanelProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [items]);

  return (
    <>
      <button
        type="button"
        className="glass-pill transcript-drawer-toggle"
        onClick={onToggleDrawer}
        aria-expanded={drawerOpen}
        aria-controls="sclera-transcript-panel"
      >
        {drawerOpen ? "Hide Transcript" : "Transcript"}
      </button>

      <aside
        id="sclera-transcript-panel"
        className={`glass-surface transcript-panel ${drawerOpen ? "is-open" : ""}`}
        aria-label="Conversation transcript"
      >
        <div
          style={{
            padding: "14px 16px 10px",
            borderBottom: "1px solid var(--glass-border)",
            fontSize: "12px",
            fontWeight: 600,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: "var(--text-secondary)",
          }}
        >
          Transcript
        </div>

        <div
          ref={scrollRef}
          aria-live="polite"
          style={{
            flex: 1,
            overflowY: "auto",
            padding: "12px",
            display: "flex",
            flexDirection: "column",
            gap: "8px",
          }}
        >
          {items.length === 0 ? (
            <p
              style={{
                margin: "8px 4px",
                fontSize: "13px",
                lineHeight: 1.5,
                color: "var(--text-muted)",
              }}
            >
              Click the orb to start talking with Sclera. Click any line here to
              correct it.
            </p>
          ) : (
            items.map((item, idx) => (
              <TranscriptLine
                key={item.id}
                item={item}
                isLiveLine={idx === items.length - 1 && !item.final}
                onCommitEdit={onEditLine}
              />
            ))
          )}
        </div>
      </aside>
    </>
  );
}
