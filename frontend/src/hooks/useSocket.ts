import { useCallback, useEffect, useRef } from "react";
import { useScleraStore, type ScleraMode, type ScleraState } from "../store/useScleraStore";

interface UseSocketOptions {
  onAudioOut: (buf: ArrayBuffer) => void;
  onInterrupted: () => void;
}

export function useSocket({ onAudioOut, onInterrupted }: UseSocketOptions) {
  const wsRef = useRef<WebSocket | null>(null);
  const onAudioOutRef = useRef(onAudioOut);
  const onInterruptedRef = useRef(onInterrupted);
  onAudioOutRef.current = onAudioOut;
  onInterruptedRef.current = onInterrupted;

  const setConnected = useScleraStore((s) => s.setConnected);
  const setOrbState = useScleraStore((s) => s.setOrbState);
  const setMode = useScleraStore((s) => s.setMode);
  const setUserName = useScleraStore((s) => s.setUserName);
  const setActiveModel = useScleraStore((s) => s.setActiveModel);
  const setLastLatencyMs = useScleraStore((s) => s.setLastLatencyMs);
  const setLastError = useScleraStore((s) => s.setLastError);
  const upsertTranscript = useScleraStore((s) => s.upsertTranscript);
  const finalizeTranscript = useScleraStore((s) => s.finalizeTranscript);
  const pushActionLog = useScleraStore((s) => s.pushActionLog);
  const setPendingConfirm = useScleraStore((s) => s.setPendingConfirm);
  const setKillSwitchActive = useScleraStore((s) => s.setKillSwitchActive);

  useEffect(() => {
    let closedByCleanup = false;
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws/voice`;
    const ws = new WebSocket(wsUrl);
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
      setLastError(null);
    };

    ws.onclose = () => {
      setConnected(false);
      if (!closedByCleanup) {
        setOrbState("idle");
      }
    };

    ws.onerror = () => {
      setLastError("WebSocket connection error");
    };

    ws.onmessage = (evt) => {
      if (evt.data instanceof ArrayBuffer) {
        onAudioOutRef.current(evt.data);
        return;
      }

      try {
        const msg = JSON.parse(evt.data as string);
        switch (msg.type) {
          case "session.ready":
            setUserName(msg.user_name ?? null);
            if (msg.mode === "learn" || msg.mode === "assist") {
              setMode(msg.mode);
            }
            if (msg.provider_status?.capabilities?.voice_brain?.active) {
              setActiveModel(msg.provider_status.capabilities.voice_brain.active);
            }
            break;
          case "state.changed":
            if (msg.state) {
              setOrbState(msg.state as ScleraState);
            }
            break;
          case "mode.changed":
            if (msg.current === "learn" || msg.current === "assist") {
              setMode(msg.current as ScleraMode);
            }
            break;
          case "transcript.input":
            upsertTranscript("user", msg.text ?? "", Boolean(msg.final));
            break;
          case "transcript.output":
            upsertTranscript("sclera", msg.text ?? "", Boolean(msg.final));
            break;
          case "voice.interrupted":
            finalizeTranscript();
            onInterruptedRef.current();
            break;
          case "turn.complete":
            finalizeTranscript();
            setOrbState("listening");
            break;
          case "latency.metric":
            if (typeof msg.first_audio_ms === "number") {
              setLastLatencyMs(msg.first_audio_ms);
            }
            break;
          case "provider.status":
            if (msg.status?.capabilities?.voice_brain?.active) {
              setActiveModel(msg.status.capabilities.voice_brain.active);
            }
            break;
          case "provider.fallback":
            if (msg.to) {
              setActiveModel(msg.to);
            }
            break;
          case "computer.action":
            pushActionLog({
              tool: msg.tool ?? "browser",
              status: msg.status ?? "running",
              summary: msg.summary ?? "",
              url: msg.url,
            });
            break;
          case "computer.confirmation_required":
            setPendingConfirm({
              confirmationId: msg.confirmation_id,
              tool: msg.tool ?? "browser",
              summary: msg.summary ?? "Confirm action",
              url: msg.details?.url,
            });
            break;
          case "computer.confirmation_resolved":
            setPendingConfirm(null);
            break;
          case "computer.kill_switch":
            setKillSwitchActive(Boolean(msg.active));
            break;
          case "error":
            setLastError(msg.message ?? "Unknown error");
            break;
          default:
            break;
        }
      } catch {
        // ignore non-JSON text frames
      }
    };

    return () => {
      closedByCleanup = true;
      ws.close();
      wsRef.current = null;
    };
  }, [
    setActiveModel,
    setConnected,
    setLastError,
    setLastLatencyMs,
    setMode,
    setOrbState,
    setUserName,
    upsertTranscript,
    finalizeTranscript,
    pushActionLog,
    setPendingConfirm,
    setKillSwitchActive,
  ]);

  const sendJson = useCallback((payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  }, []);

  const sendBinary = useCallback((buffer: ArrayBuffer) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(buffer);
    }
  }, []);

  return { sendJson, sendBinary };
}
