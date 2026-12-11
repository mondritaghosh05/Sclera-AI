import type { ScleraMode } from "../store/useScleraStore";

export interface SessionInfoResponse {
  user_name: string | null;
  mode: ScleraMode;
}

export async function fetchSessionInfo(): Promise<SessionInfoResponse> {
  const res = await fetch("/api/session/info");
  if (!res.ok) {
    throw new Error(`Failed to fetch session info (${res.status})`);
  }
  return res.json();
}

export async function switchSessionMode(mode: ScleraMode): Promise<{ previous: ScleraMode; current: ScleraMode }> {
  const res = await fetch("/api/session/mode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  });
  if (!res.ok) {
    throw new Error(`Failed to switch mode (${res.status})`);
  }
  return res.json();
}
