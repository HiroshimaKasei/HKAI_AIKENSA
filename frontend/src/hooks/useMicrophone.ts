// The microphone of the station PC, cut into sentences: a sentence begins when somebody speaks louder than the noise of
// the room and ends after a short silence. Nothing is recorded: each sentence goes to AIKENSA on this PC and is gone.
import { useCallback, useEffect, useRef } from "react";

const RATE = 16000; // what Whisper needs
const FRAME = 320; // samples: 20 ms
const BEFORE = 15; // frames kept from before the first loud one: 0.3 s, the start of a word is quiet
const SILENCE = 40; // frames: 0.8 s end a sentence
const LOUD = 8; // frames of voice a sentence needs at least
const LONGEST = 600; // frames: 12 s
const NOISE = { start: 0.004, over: 2.6, least: 0.006 }; // a voice is so much louder than the room

const WORKLET = `registerProcessor("aikensa-mic", class extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(${FRAME}); this.n = 0; }
  process(inputs) {
    const x = inputs[0][0];
    if (x) for (let i = 0; i < x.length; i++) {
      this.buf[this.n++] = x[i];
      if (this.n === ${FRAME}) { this.port.postMessage(this.buf.slice()); this.n = 0; }
    }
    return true;
  }
});`;

/** Cuts a stream of frames into sentences (16 bit sound). */
function sentenceCutter(done: (sound: ArrayBuffer) => void) {
  let floor = NOISE.start;
  let before: Float32Array[] = [];
  let taken: Float32Array[] = [];
  let loud = 0;
  let quiet = 0;
  const reset = () => {
    before = [];
    taken = [];
    loud = quiet = 0;
  };
  const feed = (frame: Float32Array) => {
    let sum = 0;
    for (const v of frame) sum += v * v;
    const level = Math.sqrt(sum / frame.length);
    const voice = level > Math.max(NOISE.least, floor * NOISE.over);
    // the room: falls quickly, rises slowly, also during a sentence (a machine that starts up would else never end it)
    floor += (level - floor) * (level < floor ? 0.1 : voice ? 0.002 : 0.02);
    if (!taken.length) {
      before.push(frame);
      if (before.length > BEFORE) before.shift();
      if (!voice) return;
      taken = before;
      before = [];
    } else taken.push(frame);
    loud += voice ? 1 : 0;
    quiet = voice ? 0 : quiet + 1;
    if (quiet < SILENCE && taken.length < LONGEST) return;
    const frames = taken;
    const enough = loud >= LOUD;
    reset();
    if (!enough) return;
    const out = new Int16Array(frames.length * FRAME);
    frames.forEach((f, i) => f.forEach((v, k) => (out[i * FRAME + k] = Math.max(-1, Math.min(1, v)) * 32767)));
    done(out.buffer);
  };
  return { feed, reset };
}

/** ``open`` asks for the microphone (throws when it is refused or missing). ``deaf``: she speaks now, hear nothing. */
export function useMicrophone(onSentence: (sound: ArrayBuffer) => void) {
  const used = useRef<{ stream: MediaStream; ctx: AudioContext } | null>(null);
  const deaf = useRef(false);
  const heard = useRef(onSentence);
  heard.current = onSentence;

  const close = useCallback(() => {
    used.current?.stream.getTracks().forEach((track) => track.stop());
    void used.current?.ctx.close();
    used.current = null;
  }, []);
  const open = useCallback(async () => {
    close();
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const ctx = new AudioContext({ sampleRate: RATE });
    used.current = { stream, ctx };
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
    await ctx.audioWorklet.addModule(url).finally(() => URL.revokeObjectURL(url));
    const node = new AudioWorkletNode(ctx, "aikensa-mic");
    const cutter = sentenceCutter((sound) => heard.current(sound));
    node.port.onmessage = (e: MessageEvent<Float32Array>) => (deaf.current ? cutter.reset() : cutter.feed(e.data));
    ctx.createMediaStreamSource(stream).connect(node);
    await ctx.resume();
  }, [close]);
  useEffect(() => close, [close]);
  return { open, close, deaf };
}
