import { useCallback, useEffect, useRef } from "react";
import { orbAudioTelemetry, useScleraStore } from "../store/useScleraStore";

function floatTo16BitPCM(input: Float32Array): ArrayBuffer {
  const buffer = new ArrayBuffer(input.length * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < input.length; i += 1) {
    const s = Math.max(-1, Math.min(1, input[i]));
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

function downsampleBuffer(
  buffer: Float32Array,
  inputRate: number,
  targetRate: number
): Float32Array {
  if (inputRate === targetRate) return buffer;
  const ratio = inputRate / targetRate;
  const newLength = Math.round(buffer.length / ratio);
  const result = new Float32Array(newLength);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < result.length) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i += 1) {
      accum += buffer[i];
      count += 1;
    }
    result[offsetResult] = count > 0 ? accum / count : 0;
    offsetResult += 1;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}

function bandAverage(bins: Uint8Array, start: number, end: number): number {
  const s = Math.max(0, start);
  const e = Math.min(bins.length, end);
  if (e <= s) return 0;
  let sum = 0;
  for (let i = s; i < e; i += 1) {
    sum += bins[i];
  }
  return sum / ((e - s) * 255);
}

export function useVoice(sendAudioBytes: (buf: ArrayBuffer) => void) {
  const setMicLevel = useScleraStore((s) => s.setMicLevel);
  const setOutputLevel = useScleraStore((s) => s.setOutputLevel);

  const captureCtxRef = useRef<AudioContext | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const inputAnalyserRef = useRef<AnalyserNode | null>(null);
  const outputAnalyserRef = useRef<AnalyserNode | null>(null);
  const nextPlayTimeRef = useRef<number>(0);
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());

  // 60fps AnalyserNode sampler feeding orbAudioTelemetry without React re-renders
  useEffect(() => {
    let rafId = 0;
    let inputBins: Uint8Array<ArrayBuffer> | null = null;
    let outputBins: Uint8Array<ArrayBuffer> | null = null;

    const sample = () => {
      const inAn = inputAnalyserRef.current;
      if (inAn) {
        if (!inputBins || inputBins.length !== inAn.frequencyBinCount) {
          inputBins = new Uint8Array(inAn.frequencyBinCount);
        }
        inAn.getByteFrequencyData(inputBins);
        const bass = Math.min(1, bandAverage(inputBins, 1, 5) * 1.9);
        const mid = Math.min(1, bandAverage(inputBins, 5, 22) * 2.1);
        orbAudioTelemetry.micBass = bass;
        orbAudioTelemetry.micMid = mid;
        orbAudioTelemetry.micLevel = Math.min(1, bass * 0.4 + mid * 0.6);
      } else {
        orbAudioTelemetry.micBass *= 0.82;
        orbAudioTelemetry.micMid *= 0.82;
        orbAudioTelemetry.micLevel *= 0.82;
      }

      const outAn = outputAnalyserRef.current;
      if (outAn && activeSourcesRef.current.size > 0) {
        if (!outputBins || outputBins.length !== outAn.frequencyBinCount) {
          outputBins = new Uint8Array(outAn.frequencyBinCount);
        }
        outAn.getByteFrequencyData(outputBins);
        const bass = Math.min(1, bandAverage(outputBins, 1, 6) * 1.85);
        const mid = Math.min(1, bandAverage(outputBins, 6, 30) * 2.15);
        const high = Math.min(1, bandAverage(outputBins, 30, 72) * 2.4);
        orbAudioTelemetry.bass = bass;
        orbAudioTelemetry.mid = mid;
        orbAudioTelemetry.high = high;
        orbAudioTelemetry.outputLevel = Math.min(1, bass * 0.35 + mid * 0.5 + high * 0.15);
      } else {
        orbAudioTelemetry.bass *= 0.8;
        orbAudioTelemetry.mid *= 0.8;
        orbAudioTelemetry.high *= 0.8;
        orbAudioTelemetry.outputLevel *= 0.8;
      }

      rafId = requestAnimationFrame(sample);
    };

    rafId = requestAnimationFrame(sample);
    return () => cancelAnimationFrame(rafId);
  }, []);

  const ensurePlaybackCtx = useCallback(() => {
    if (!playbackCtxRef.current || playbackCtxRef.current.state === "closed") {
      const ctx = new AudioContext({ sampleRate: 24000 });
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      analyser.smoothingTimeConstant = 0.65;
      analyser.connect(ctx.destination);
      playbackCtxRef.current = ctx;
      outputAnalyserRef.current = analyser;
      nextPlayTimeRef.current = ctx.currentTime;
    }
    if (playbackCtxRef.current.state === "suspended") {
      void playbackCtxRef.current.resume();
    }
    return playbackCtxRef.current;
  }, []);

  const flushPlayback = useCallback(() => {
    for (const src of activeSourcesRef.current) {
      try {
        src.stop();
      } catch {
        // ignore already-stopped sources
      }
    }
    activeSourcesRef.current.clear();
    if (playbackCtxRef.current) {
      nextPlayTimeRef.current = playbackCtxRef.current.currentTime;
    }
    orbAudioTelemetry.outputLevel = 0;
    orbAudioTelemetry.bass = 0;
    orbAudioTelemetry.mid = 0;
    orbAudioTelemetry.high = 0;
    setOutputLevel(0);
  }, [setOutputLevel]);

  const playPcm24k = useCallback(
    (arrayBuffer: ArrayBuffer) => {
      const ctx = ensurePlaybackCtx();
      const view = new DataView(arrayBuffer);
      const sampleCount = Math.floor(arrayBuffer.byteLength / 2);
      if (sampleCount <= 0) return;

      const audioBuffer = ctx.createBuffer(1, sampleCount, 24000);
      const channel = audioBuffer.getChannelData(0);
      let sumSq = 0;
      for (let i = 0; i < sampleCount; i += 1) {
        const sample = view.getInt16(i * 2, true) / 32768;
        channel[i] = sample;
        sumSq += sample * sample;
      }
      const rms = Math.sqrt(sumSq / sampleCount);
      setOutputLevel(Math.min(1, rms * 3.5));

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      if (outputAnalyserRef.current) {
        source.connect(outputAnalyserRef.current);
      } else {
        source.connect(ctx.destination);
      }

      const now = ctx.currentTime;
      const startAt = Math.max(now + 0.01, nextPlayTimeRef.current);
      nextPlayTimeRef.current = startAt + audioBuffer.duration;

      activeSourcesRef.current.add(source);
      source.onended = () => {
        activeSourcesRef.current.delete(source);
        if (activeSourcesRef.current.size === 0) {
          setOutputLevel(0);
        }
      };
      source.start(startAt);
    },
    [ensurePlaybackCtx, setOutputLevel]
  );

  const startMic = useCallback(async () => {
    ensurePlaybackCtx();
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    streamRef.current = stream;

    const ctx = new AudioContext();
    if (ctx.state === "suspended") {
      await ctx.resume();
    }
    captureCtxRef.current = ctx;
    const source = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 128;
    analyser.smoothingTimeConstant = 0.72;
    inputAnalyserRef.current = analyser;

    const processor = ctx.createScriptProcessor(2048, 1, 1);
    processorRef.current = processor;

    // Mute monitor gain so ScriptProcessor runs without feeding mic back to speakers
    const silentGain = ctx.createGain();
    silentGain.gain.value = 0;

    processor.onaudioprocess = (event) => {
      if (ctx.state === "suspended") {
        void ctx.resume();
      }
      const input = event.inputBuffer.getChannelData(0);
      let sumSq = 0;
      for (let i = 0; i < input.length; i += 1) {
        sumSq += input[i] * input[i];
      }
      const rms = Math.sqrt(sumSq / input.length);
      setMicLevel(Math.min(1, rms * 4.5));

      const downsampled = downsampleBuffer(input, ctx.sampleRate, 16000);
      const pcm16 = floatTo16BitPCM(downsampled);
      sendAudioBytes(pcm16);
    };

    source.connect(analyser);
    analyser.connect(processor);
    processor.connect(silentGain);
    silentGain.connect(ctx.destination);
  }, [ensurePlaybackCtx, sendAudioBytes, setMicLevel]);

  const stopMic = useCallback(() => {
    inputAnalyserRef.current = null;
    if (processorRef.current) {
      processorRef.current.disconnect();
      processorRef.current = null;
    }
    if (captureCtxRef.current) {
      void captureCtxRef.current.close();
      captureCtxRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    flushPlayback();
    orbAudioTelemetry.micLevel = 0;
    orbAudioTelemetry.micBass = 0;
    orbAudioTelemetry.micMid = 0;
    setMicLevel(0);
  }, [flushPlayback, setMicLevel]);

  return {
    startMic,
    stopMic,
    playPcm24k,
    flushPlayback,
  };
}
