import { useEffect, useRef } from "react";
import {
  orbAudioTelemetry,
  type ScleraMode,
  type ScleraState,
} from "../../store/useScleraStore";

interface OrbMotionParams {
  orbState: ScleraState;
  mode: ScleraMode;
  outputLevel: number;
}

export function useOrbMotion({ orbState, mode, outputLevel }: OrbMotionParams) {
  const streaksRef = useRef<HTMLDivElement | null>(null);
  const ribbonARef = useRef<HTMLDivElement | null>(null);
  const ribbonBRef = useRef<HTMLDivElement | null>(null);
  const vocalCoreRef = useRef<HTMLDivElement | null>(null);
  const haloRef = useRef<HTMLDivElement | null>(null);
  const sphereRef = useRef<HTMLButtonElement | null>(null);

  const stateRef = useRef({ orbState, mode, outputLevel });
  stateRef.current = { orbState, mode, outputLevel };

  useEffect(() => {
    const prefersReduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)"
    ).matches;
    let rafId = 0;
    let lastTs = performance.now();
    let streakAngle = 0;
    let ribbonAAngle = 0;
    let ribbonBAngle = 0;
    let haloAngle = 0;
    let currentSpeed = 14;

    // Smoothed vocal/mic energy states
    let smoothVocal = 0;
    let smoothBass = 0;
    let smoothHigh = 0;
    let smoothMic = 0;

    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;

      const { orbState: s, mode: m, outputLevel: outLvl } = stateRef.current;
      const modeMult = m === "assist" ? 1.25 : 1.0;

      // Read 60fps AnalyserNode telemetry (with fallback to outputLevel prop)
      const targetVocal =
        s === "speaking"
          ? Math.max(
              outLvl * 0.7,
              orbAudioTelemetry.bass * 0.45 + orbAudioTelemetry.mid * 0.55
            )
          : 0;
      const targetBass = s === "speaking" ? orbAudioTelemetry.bass : 0;
      const targetHigh = s === "speaking" ? orbAudioTelemetry.high : 0;
      const targetMic = s === "listening" ? orbAudioTelemetry.micLevel : 0;

      // Fast attack, smooth organic release for syllable lip-sync feel
      const vocalAlpha = 1 - Math.exp(-(targetVocal > smoothVocal ? 18 : 9) * dt);
      smoothVocal += (targetVocal - smoothVocal) * vocalAlpha;
      smoothBass += (targetBass - smoothBass) * (1 - Math.exp(-12 * dt));
      smoothHigh += (targetHigh - smoothHigh) * (1 - Math.exp(-14 * dt));
      smoothMic += (targetMic - smoothMic) * (1 - Math.exp(-10 * dt));

      let targetSpeed = 14 * modeMult;
      if (s === "listening") {
        targetSpeed = (56 + smoothMic * 28) * modeMult;
      } else if (s === "speaking") {
        targetSpeed = (30 + smoothVocal * 42) * modeMult;
      } else if (s === "thinking" || s === "acting") {
        targetSpeed = 10 * modeMult;
      }

      if (prefersReduced) {
        targetSpeed *= 0.2;
      }

      const speedAlpha = 1 - Math.exp(-5.5 * dt);
      currentSpeed += (targetSpeed - currentSpeed) * speedAlpha;

      streakAngle = (streakAngle + currentSpeed * dt) % 360;
      ribbonAAngle = (ribbonAAngle + currentSpeed * 1.35 * dt) % 360;
      ribbonBAngle = (ribbonBAngle - currentSpeed * 0.9 * dt + 360) % 360;
      const haloSpeed = s === "listening" ? 6 : 12;
      haloAngle =
        (haloAngle + (prefersReduced ? haloSpeed * 0.2 : haloSpeed) * dt) % 360;

      if (streaksRef.current) {
        streaksRef.current.style.transform = `rotate(${streakAngle.toFixed(2)}deg)`;
      }

      if (ribbonARef.current) {
        const scaleA = prefersReduced
          ? 1
          : 0.94 + smoothVocal * 0.26 + smoothMic * 0.08;
        const squishA = prefersReduced ? 1 : 1 + smoothHigh * 0.14;
        ribbonARef.current.style.transform = `rotate(${ribbonAAngle.toFixed(2)}deg) scale(${scaleA.toFixed(3)}, ${(scaleA * squishA).toFixed(3)})`;
        ribbonARef.current.style.opacity = (
          0.42 +
          smoothVocal * 0.45 +
          smoothMic * 0.18
        ).toFixed(3);
      }

      if (ribbonBRef.current) {
        const scaleB = prefersReduced
          ? 1
          : 0.96 + smoothBass * 0.24 + smoothMic * 0.06;
        ribbonBRef.current.style.transform = `rotate(${ribbonBAngle.toFixed(2)}deg) scale(${scaleB.toFixed(3)})`;
        ribbonBRef.current.style.opacity = (
          0.36 +
          smoothBass * 0.42 +
          smoothMic * 0.14
        ).toFixed(3);
      }

      if (vocalCoreRef.current) {
        const coreScale = prefersReduced
          ? 0.72
          : s === "speaking"
            ? 0.56 + smoothVocal * 0.52
            : s === "listening"
              ? 0.58 + smoothMic * 0.18
              : 0.52;
        const coreOpacity =
          s === "speaking"
            ? 0.22 + smoothVocal * 0.72
            : s === "listening"
              ? 0.18 + smoothMic * 0.35
              : 0.12;
        vocalCoreRef.current.style.transform = `scale(${coreScale.toFixed(3)})`;
        vocalCoreRef.current.style.opacity = Math.min(0.95, coreOpacity).toFixed(3);
      }

      if (haloRef.current) {
        haloRef.current.style.transform = `rotate(${haloAngle.toFixed(2)}deg)`;
      }

      if (sphereRef.current) {
        if (s === "speaking") {
          const boost = 1 + Math.min(0.28, smoothVocal * 0.28);
          sphereRef.current.style.setProperty(
            "--orb-speaking-brightness",
            boost.toFixed(3)
          );
          sphereRef.current.style.setProperty(
            "--orb-rim-energy",
            (0.72 + smoothVocal * 0.28).toFixed(3)
          );
        } else if (s === "listening") {
          sphereRef.current.style.setProperty(
            "--orb-speaking-brightness",
            (1.12 + smoothMic * 0.12).toFixed(3)
          );
          sphereRef.current.style.setProperty(
            "--orb-rim-energy",
            (0.78 + smoothMic * 0.22).toFixed(3)
          );
        } else {
          sphereRef.current.style.setProperty("--orb-speaking-brightness", "1");
          sphereRef.current.style.setProperty("--orb-rim-energy", "0.72");
        }
      }

      rafId = requestAnimationFrame(tick);
    };

    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, []);

  return {
    streaksRef,
    ribbonARef,
    ribbonBRef,
    vocalCoreRef,
    haloRef,
    sphereRef,
  };
}
