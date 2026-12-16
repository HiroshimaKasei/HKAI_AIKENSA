// The speaker of the station PC for あい-ちゃん: one sound at a time. While it plays, her mouth follows the loudness of the
// voice (every .aichan-mouth on the screen), so she never moves her mouth without a sound or talks with a closed one.
import { useSyncExternalStore } from "react";

const LOUD = 0.09; // loudness (RMS) of an open vowel: the mouth is wide open
const SHUT = 0.14; // part of its height a closed mouth keeps

let out: { ctx: AudioContext; meter: AnalyserNode } | null = null;
let stopNow: (() => void) | null = null;
let held = false; // an inspection runs: the voice waits too
let sounding = false;
const watchers = new Set<() => void>();

function getOut() {
  if (out) return out;
  const ctx = new AudioContext();
  const meter = ctx.createAnalyser();
  meter.fftSize = 1024;
  meter.connect(ctx.destination);
  if (held) void ctx.suspend();
  return (out = { ctx, meter });
}

let over: ReturnType<typeof setTimeout> | undefined;
function setSounding(on: boolean) {
  clearTimeout(over);
  if (on === sounding) return;
  if (!on) {
    over = setTimeout(quiet, 300); // between two sentences her mouth is only shut
    return;
  }
  sounding = true;
  watchers.forEach((f) => f());
  moveMouth();
}
function quiet() {
  sounding = false;
  watchers.forEach((f) => f());
  for (const m of document.querySelectorAll<SVGElement>(".aichan-mouth")) m.removeAttribute("style");
}

function moveMouth() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const { meter } = getOut();
  const wave = new Float32Array(meter.fftSize);
  let open = 0;
  const frame = () => {
    if (!sounding) return;
    if (!held) {
      meter.getFloatTimeDomainData(wave);
      const level = Math.min(1, Math.sqrt(wave.reduce((sum, v) => sum + v * v, 0) / wave.length) / LOUD);
      open += (level - open) * (level > open ? 0.6 : 0.3); // opens quickly, closes a little slower
      const shape = `scale(${(0.8 + open * 0.2).toFixed(2)}, ${(SHUT + open * (1 - SHUT)).toFixed(2)})`;
      for (const m of document.querySelectorAll<SVGElement>(".aichan-mouth")) {
        m.style.animation = "none";
        m.style.transform = shape;
      }
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

/** Needs a click or a key press on the page before the first sound (a rule of browsers). */
export const wakeSpeaker = () => (held ? Promise.resolve() : getOut().ctx.resume());

/** Plays a WAV; resolves when it is over or was stopped. */
export async function playVoice(wav: ArrayBuffer): Promise<void> {
  const { ctx, meter } = getOut();
  const sound = await ctx.decodeAudioData(wav);
  stopVoice();
  void wakeSpeaker();
  await new Promise<void>((resolve) => {
    const source = ctx.createBufferSource();
    let left = sound.duration * 1000 + 3000; // a PC without a speaker may never tell that the sound is over
    const timer = setInterval(() => !held && (left -= 500) < 0 && end(), 500);
    const end = () => {
      if (stopNow !== end) return;
      stopNow = null;
      clearInterval(timer);
      source.onended = null;
      source.stop();
      source.disconnect();
      setSounding(false);
      resolve();
    };
    stopNow = end;
    source.buffer = sound;
    source.connect(meter);
    source.onended = end;
    source.start();
    setSounding(true);
  });
}

export const stopVoice = () => stopNow?.();

/** Nothing moves and nothing is said while an inspection runs; she goes on after it. */
export function holdVoice(on: boolean) {
  held = on;
  if (out) void (on ? out.ctx.suspend() : out.ctx.resume());
}

const watch = (f: () => void) => {
  watchers.add(f);
  return () => watchers.delete(f);
};
/** A sound of hers is heard now. */
export const useSounding = () => useSyncExternalStore(watch, () => sounding);
