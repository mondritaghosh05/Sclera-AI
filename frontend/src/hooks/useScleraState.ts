import { useCallback, useEffect, useRef } from "react";
import { fetchSessionInfo, switchSessionMode } from "../services/api";
import { useScleraStore, type ScleraMode } from "../store/useScleraStore";
import { useSocket } from "./useSocket";
import { useVoice } from "./useVoice";

export function useScleraState() {
  const sessionActive = useScleraStore((s) => s.sessionActive);
  const setSessionActive = useScleraStore((s) => s.setSessionActive);
  const setMode = useScleraStore((s) => s.setMode);
  const setUserName = useScleraStore((s) => s.setUserName);
  const setOrbState = useScleraStore((s) => s.setOrbState);
  const setLastError = useScleraStore((s) => s.setLastError);
  const editTranscriptLine = useScleraStore((s) => s.editTranscriptLine);

  const sendBinaryRef = useRef<(buf: ArrayBuffer) => void>(() => {});
  const voice = useVoice((buf) => sendBinaryRef.current(buf));

  const { sendJson, sendBinary } = useSocket({
    onAudioOut: voice.playPcm24k,
    onInterrupted: voice.flushPlayback,
  });
  sendBinaryRef.current = sendBinary;

  useEffect(() => {
    fetchSessionInfo()
      .then((info) => {
        setUserName(info.user_name);
        setMode(info.mode);
      })
      .catch(() => {
        // WebSocket session.ready will also populate this when backend comes up
      });
  }, [setMode, setUserName]);

  const toggleSession = useCallback(async () => {
    if (sessionActive) {
      voice.stopMic();
      sendJson({ type: "session.stop" });
      setSessionActive(false);
      setOrbState("idle");
      return;
    }

    try {
      setLastError(null);
      await voice.startMic();
      sendJson({ type: "session.start" });
      setSessionActive(true);
    } catch (err) {
      setLastError(
        err instanceof Error ? err.message : "Microphone permission denied"
      );
      setSessionActive(false);
      setOrbState("idle");
    }
  }, [sendJson, sessionActive, setLastError, setOrbState, setSessionActive, voice]);

  const handleModeSwitch = useCallback(
    async (nextMode: ScleraMode) => {
      setMode(nextMode);
      sendJson({ type: "mode.switch", mode: nextMode });
      try {
        await switchSessionMode(nextMode);
      } catch {
        // Fallback handled via WebSocket if REST fails
      }
    },
    [sendJson, setMode]
  );

  const handleEditLine = useCallback(
    (lineId: string, newText: string) => {
      editTranscriptLine(lineId, newText);
      sendJson({
        type: "transcript.line_edited",
        line_id: lineId,
        new_text: newText,
      });
    },
    [editTranscriptLine, sendJson]
  );

  const handleConfirmAction = useCallback(
    (confirmationId: string, approved: boolean) => {
      sendJson({
        type: "computer.confirm_response",
        confirmation_id: confirmationId,
        approved,
      });
      useScleraStore.getState().setPendingConfirm(null);
    },
    [sendJson]
  );

  const handleKillSwitch = useCallback(
    (reset = false) => {
      sendJson({
        type: "computer.kill_switch",
        reset,
      });
      useScleraStore.getState().setKillSwitchActive(!reset);
    },
    [sendJson]
  );

  return {
    toggleSession,
    handleModeSwitch,
    handleEditLine,
    handleConfirmAction,
    handleKillSwitch,
  };
}
