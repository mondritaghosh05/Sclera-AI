import type { ScleraMode, ScleraState } from "../../store/useScleraStore";
import { useOrbMotion } from "./useOrbMotion";
import "./orb.css";

interface OrbProps {
  orbState: ScleraState;
  mode: ScleraMode;
  outputLevel: number;
  sessionActive: boolean;
  onToggle: () => void;
}

export function Orb({
  orbState,
  mode,
  outputLevel,
  sessionActive,
  onToggle,
}: OrbProps) {
  const {
    streaksRef,
    ribbonARef,
    ribbonBRef,
    vocalCoreRef,
    haloRef,
    sphereRef,
  } = useOrbMotion({
    orbState,
    mode,
    outputLevel,
  });

  const label = sessionActive
    ? `Sclera is ${orbState}. Click to stop voice session.`
    : "Sclera is idle. Click to start voice session.";

  return (
    <div className={`orb-float-wrap state-${orbState} mode-${mode}`}>
      <div ref={haloRef} className="orb-halo" aria-hidden="true" />
      <button
        ref={sphereRef}
        type="button"
        className="orb-sphere"
        onClick={onToggle}
        aria-label={label}
        aria-pressed={sessionActive}
      >
        <div ref={streaksRef} className="orb-streaks" aria-hidden="true" />
        <div ref={ribbonARef} className="orb-vocal-ribbon orb-vocal-ribbon-a" aria-hidden="true" />
        <div ref={ribbonBRef} className="orb-vocal-ribbon orb-vocal-ribbon-b" aria-hidden="true" />
        <div ref={vocalCoreRef} className="orb-vocal-core" aria-hidden="true" />
        <div className="orb-shimmer" aria-hidden="true" />
        <div className="orb-prismatic-rim" aria-hidden="true" />
        <div className="orb-highlight" aria-hidden="true" />
      </button>
    </div>
  );
}
