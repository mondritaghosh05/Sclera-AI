interface GreetingPillProps {
  userName: string | null;
}

export function GreetingPill({ userName }: GreetingPillProps) {
  const clean = userName?.trim();
  return (
    <div
      className="glass-pill"
      style={{
        position: "fixed",
        top: "24px",
        right: "28px",
        zIndex: 10,
        padding: "8px 16px",
        fontSize: "13px",
        lineHeight: 1.2,
        color: "var(--text-primary)",
        pointerEvents: "auto",
        userSelect: "none",
      }}
    >
      {clean ? (
        <>
          Hello, <strong>{clean}</strong>
        </>
      ) : (
        "Hello"
      )}
    </div>
  );
}
