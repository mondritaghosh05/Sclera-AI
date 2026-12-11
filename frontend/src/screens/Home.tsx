import { Background } from "../components/Background";
import { GreetingPill } from "../components/GreetingPill";
import { ModePills } from "../components/ModePills";
import { Orb } from "../components/Orb/Orb";
import { StateLabel } from "../components/StateLabel";
import { TranscriptPanel } from "../components/TranscriptPanel";
import { ActionLog } from "../components/overlays/ActionLog";
import { ConfirmDialog } from "../components/overlays/ConfirmDialog";
import { useScleraState } from "../hooks/useScleraState";
import { useScleraStore } from "../store/useScleraStore";

export function Home() {
  const {
    toggleSession,
    handleModeSwitch,
    handleEditLine,
    handleConfirmAction,
    handleKillSwitch,
  } = useScleraState();

  const orbState = useScleraStore((s) => s.orbState);
  const mode = useScleraStore((s) => s.mode);
  const userName = useScleraStore((s) => s.userName);
  const outputLevel = useScleraStore((s) => s.outputLevel);
  const sessionActive = useScleraStore((s) => s.sessionActive);
  const transcript = useScleraStore((s) => s.transcript);
  const drawerOpen = useScleraStore((s) => s.drawerOpen);
  const setDrawerOpen = useScleraStore((s) => s.setDrawerOpen);
  const lastError = useScleraStore((s) => s.lastError);
  const actionLog = useScleraStore((s) => s.actionLog);
  const pendingConfirm = useScleraStore((s) => s.pendingConfirm);
  const killSwitchActive = useScleraStore((s) => s.killSwitchActive);

  return (
    <main
      style={{
        position: "relative",
        width: "100%",
        height: "100%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <Background />
      <GreetingPill userName={userName} />

      <TranscriptPanel
        items={transcript}
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen(!drawerOpen)}
        onEditLine={handleEditLine}
      />

      <section className="orb-stage" aria-label="Sclera voice assistant">
        <Orb
          orbState={orbState}
          mode={mode}
          outputLevel={outputLevel}
          sessionActive={sessionActive}
          onToggle={toggleSession}
        />
        <StateLabel orbState={orbState} />
        {lastError && (
          <div
            role="status"
            style={{
              marginTop: "10px",
              fontSize: "12px",
              color: "#fda4af",
              maxWidth: "320px",
              textAlign: "center",
            }}
          >
            {lastError}
          </div>
        )}
      </section>

      <ModePills mode={mode} onSelect={handleModeSwitch} />

      <ActionLog
        items={actionLog}
        isActing={orbState === "acting"}
        killSwitchActive={killSwitchActive}
        onKillSwitch={handleKillSwitch}
      />
      <ConfirmDialog
        pending={pendingConfirm}
        onRespond={handleConfirmAction}
      />
    </main>
  );
}
