import { create } from "zustand";

export type ScleraState = "idle" | "listening" | "thinking" | "acting" | "speaking";
export type ScleraMode = "learn" | "assist";

export interface OrbAudioTelemetry {
  micLevel: number;
  micBass: number;
  micMid: number;
  outputLevel: number;
  bass: number;
  mid: number;
  high: number;
}

/** Shared 60fps mutable telemetry read directly inside Orb's rAF loop without React re-renders. */
export const orbAudioTelemetry: OrbAudioTelemetry = {
  micLevel: 0,
  micBass: 0,
  micMid: 0,
  outputLevel: 0,
  bass: 0,
  mid: 0,
  high: 0,
};

export interface TranscriptItem {
  id: string;
  speaker: "user" | "sclera";
  text: string;
  final: boolean;
  edited?: boolean;
}

export interface ActionLogItem {
  id: string;
  tool: string;
  status: "running" | "completed" | "blocked" | "failed" | "cancelled";
  summary: string;
  url?: string;
  timestamp: string;
}

export interface PendingConfirmItem {
  confirmationId: string;
  tool: string;
  summary: string;
  url?: string;
}

interface ScleraStore {
  sessionActive: boolean;
  connected: boolean;
  orbState: ScleraState;
  mode: ScleraMode;
  userName: string | null;
  micLevel: number;
  outputLevel: number;
  transcript: TranscriptItem[];
  activeModel: string;
  lastLatencyMs: number | null;
  lastError: string | null;
  drawerOpen: boolean;
  actionLog: ActionLogItem[];
  pendingConfirm: PendingConfirmItem | null;
  killSwitchActive: boolean;

  setSessionActive: (active: boolean) => void;
  setConnected: (connected: boolean) => void;
  setOrbState: (state: ScleraState) => void;
  setMode: (mode: ScleraMode) => void;
  setUserName: (name: string | null) => void;
  setMicLevel: (level: number) => void;
  setOutputLevel: (level: number) => void;
  setActiveModel: (model: string) => void;
  setLastLatencyMs: (ms: number | null) => void;
  setLastError: (err: string | null) => void;
  setDrawerOpen: (open: boolean) => void;

  upsertTranscript: (speaker: "user" | "sclera", text: string, isFinal: boolean) => void;
  finalizeTranscript: () => void;
  editTranscriptLine: (id: string, newText: string) => void;
  pushActionLog: (entry: Omit<ActionLogItem, "id" | "timestamp">) => void;
  setPendingConfirm: (item: PendingConfirmItem | null) => void;
  setKillSwitchActive: (active: boolean) => void;
}

let lineCounter = 0;
function nextLineId(): string {
  lineCounter += 1;
  return `line-${lineCounter}`;
}

export const useScleraStore = create<ScleraStore>((set) => ({
  sessionActive: false,
  connected: false,
  orbState: "idle",
  mode: "learn",
  userName: null,
  micLevel: 0,
  outputLevel: 0,
  transcript: [],
  activeModel: "gemini-4-live",
  lastLatencyMs: null,
  lastError: null,
  drawerOpen: false,
  actionLog: [],
  pendingConfirm: null,
  killSwitchActive: false,

  setSessionActive: (sessionActive) => set({ sessionActive }),
  setConnected: (connected) => set({ connected }),
  setOrbState: (orbState) => set({ orbState }),
  setMode: (mode) => set({ mode }),
  setUserName: (userName) => set({ userName }),
  setMicLevel: (micLevel) => set({ micLevel }),
  setOutputLevel: (outputLevel) => set({ outputLevel }),
  setActiveModel: (activeModel) => set({ activeModel }),
  setLastLatencyMs: (lastLatencyMs) => set({ lastLatencyMs }),
  setLastError: (lastError) => set({ lastError }),
  setDrawerOpen: (drawerOpen) => set({ drawerOpen }),

  upsertTranscript: (speaker, text, isFinal) =>
    set((state) => {
      const cleaned = text;
      if (!cleaned && !isFinal) return state;
      const items = [...state.transcript];
      const last = items[items.length - 1];

      if (last && last.speaker === speaker && !last.final) {
        const merged =
          cleaned && last.text && !cleaned.startsWith(last.text)
            ? `${last.text}${cleaned}`
            : cleaned || last.text;
        items[items.length - 1] = {
          ...last,
          text: merged,
          final: isFinal,
        };
        return { transcript: items };
      }

      if (!cleaned.trim()) return state;
      items.push({
        id: nextLineId(),
        speaker,
        text: cleaned,
        final: isFinal,
      });
      return { transcript: items };
    }),

  finalizeTranscript: () =>
    set((state) => ({
      transcript: state.transcript.map((item) =>
        item.final ? item : { ...item, final: true }
      ),
    })),

  editTranscriptLine: (id, newText) =>
    set((state) => ({
      transcript: state.transcript.map((item) =>
        item.id === id ? { ...item, text: newText, edited: true, final: true } : item
      ),
    })),

  pushActionLog: (entry) =>
    set((state) => {
      const next: ActionLogItem = {
        ...entry,
        id: `act-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      };
      return { actionLog: [next, ...state.actionLog].slice(0, 12) };
    }),

  setPendingConfirm: (pendingConfirm) => set({ pendingConfirm }),
  setKillSwitchActive: (killSwitchActive) => set({ killSwitchActive }),
}));
