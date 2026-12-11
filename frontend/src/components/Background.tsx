import type { CSSProperties } from "react";

const wrapperStyle: CSSProperties = {
  position: "fixed",
  inset: 0,
  zIndex: 0,
  pointerEvents: "none",
  background:
    "radial-gradient(ellipse 75% 70% at 50% 45%, var(--bg-radial-center) 0%, var(--bg-radial-mid) 48%, var(--bg-deep) 100%)",
};

const gridStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  backgroundImage:
    "linear-gradient(to right, var(--grid-line) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-line) 1px, transparent 1px)",
  backgroundSize: "48px 48px",
  maskImage:
    "radial-gradient(ellipse 68% 65% at 50% 48%, rgba(0,0,0,0.95) 0%, rgba(0,0,0,0.35) 55%, transparent 90%)",
  WebkitMaskImage:
    "radial-gradient(ellipse 68% 65% at 50% 48%, rgba(0,0,0,0.95) 0%, rgba(0,0,0,0.35) 55%, transparent 90%)",
};

export function Background() {
  return (
    <div style={wrapperStyle} aria-hidden="true">
      <div style={gridStyle} />
    </div>
  );
}
