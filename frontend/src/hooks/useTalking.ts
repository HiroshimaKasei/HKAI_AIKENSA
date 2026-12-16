// Talking with あい-ちゃん, without a window: the microphone is open after a click on the symbol beside her, but she only
// answers when she is called by her name (「あいーちゃん、今日は何本検査した？」, or 「あいーちゃん」 and then the question).
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type AssistantEvent, listenLocalAi, speakLocalAi } from "@/api/client";
import type { Conversation } from "@/hooks/useConversation";
import { useMicrophone } from "@/hooks/useMicrophone";
import { localText, uiLang } from "@/i18n";

/** name = waits for her name; question = she was called; answer = busy with it; speak = she still talks. */
export type Phase = "off" | "opening" | "name" | "question" | "answer" | "speak";
const QUESTION_MS = 10000; // after her name alone: so long she listens without it
// orders with a number: she reads the whole question, so a misheard number is noticed. The others she asks shortly.
const WITH_NUMBER = ["select_part", "set_employee_number", "set_ppms", "adjust_finished_count", "set_finished_count"];
const MOST = 8; // sentences read aloud; the rest stands in the bubble

interface Player {
  ctx: AudioContext;
  source: AudioBufferSourceNode | null;
  queue: Promise<ArrayBuffer | null>[]; // asked for at once, so there is no gap between sentences
  run: number; // counts up when she is told to be quiet
  running: boolean;
}

export const canTalk = () => typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
/** A long Japanese sentence in pieces, so she starts to talk sooner. */
const pieces = (text: string) => {
  const out: string[] = [];
  for (const part of text.split(/(?<=[、,，])/)) {
    const last = out[out.length - 1];
    if (last !== undefined && (last.length < 8 || part.length < 4)) out[out.length - 1] = last + part;
    else out.push(part);
  }
  return out;
};
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function useTalking(conv: Conversation) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const [phase, setPhase] = useState<Phase>("off");
  const [problem, setProblem] = useState<string | null>(null); // i18n key
  const now = useRef<Phase>("off");
  const go = useCallback((p: Phase) => {
    now.current = p;
    setPhase(p);
  }, []);
  const is = (p: Phase) => now.current === p; // read again after waiting
  const on = phase !== "off";
  const latest = useRef({ conv, lang, t });
  latest.current = { conv, lang, t };

  const hear = useRef<(sound: ArrayBuffer) => void>(() => undefined);
  const { open, close, deaf } = useMicrophone((sound) => hear.current(sound));

  // -- her voice: sentences are read one after the other; meanwhile she hears nothing (not herself either)
  const player = useRef<Player | null>(null);
  const getPlayer = () => (player.current ??= { ctx: new AudioContext(), source: null, queue: [], run: 0, running: false });
  const hush = useCallback(() => {
    const p = player.current;
    if (!p) return;
    p.run++;
    p.queue = [];
    p.source?.stop();
  }, []);
  const speak = useCallback(
    async (text: string) => {
      const p = getPlayer();
      const { lang: l } = latest.current;
      for (const x of l === "ja" ? pieces(text) : [text]) p.queue.push(speakLocalAi(x, l).catch(() => null));
      if (p.running) return;
      p.running = deaf.current = true;
      for (let next = p.queue.shift(); next !== undefined; next = p.queue.shift()) {
        const run = p.run;
        const wav = await next;
        const sound = wav && run === p.run ? await p.ctx.decodeAudioData(wav).catch(() => null) : null;
        if (!sound || run !== p.run) continue;
        await new Promise<void>((resolve) => {
          const s = (p.source = p.ctx.createBufferSource());
          s.buffer = sound;
          s.connect(p.ctx.destination);
          s.onended = () => resolve();
          s.start();
        });
        p.source = null;
      }
      await wait(250); // the echo in the room
      p.running = deaf.current = false;
    },
    [deaf],
  );

  const stop = useCallback(() => {
    if (now.current === "answer") latest.current.conv.stop();
    hush();
    close();
    go("off");
  }, [go, hush, close]);
  const start = useCallback(async () => {
    setProblem(null);
    go("opening");
    try {
      await getPlayer().ctx.resume();
      await open();
      if (now.current === "opening") go("name");
      else close();
    } catch (e) {
      close();
      go("off");
      const name = e instanceof DOMException ? e.name : "";
      setProblem(
        name === "NotAllowedError" ? "chat.talk.refused" : name === "NotFoundError" ? "chat.talk.noMic" : "chat.talk.failed",
      );
    }
  }, [go, open, close]);

  useEffect(() => {
    if (phase !== "question") return;
    const timer = setTimeout(() => go("name"), QUESTION_MS);
    return () => clearTimeout(timer);
  }, [phase, go]);

  const ask = async (text: string) => {
    go("answer");
    let said = 0;
    let failed = true;
    await latest.current.conv.send(text, false, (ev: AssistantEvent) => {
      if (is("off")) return;
      if (ev.type === "text" && ev.text.trim() && said++ < MOST) void speak(ev.text.trim());
      else if (ev.type === "clear") {
        hush();
        said = 0;
      } else if (ev.type === "done") failed = ev.empty;
      else if (ev.type === "stopped") failed = false;
    });
    if (is("off")) return;
    if (failed) void speak(latest.current.t("chat.talk.sorry"));
    go("speak");
    while (player.current?.running) await wait(100);
    if (is("speak")) go("name");
  };

  hear.current = (sound) => {
    const card = latest.current.conv.question;
    const before = now.current;
    if (!card && before !== "name" && before !== "question") return; // busy with an answer
    const expect = card ? "answer" : before === "question" ? "question" : "name";
    void listenLocalAi(sound, latest.current.lang, expect)
      .then(async (h) => {
        if (is("off")) return;
        if (card) {
          if (h.yes != null) await api.assistantAnswer(card.id, h.yes).catch(() => undefined);
          return;
        }
        if (now.current !== before || !h.called) return;
        if (h.text) await ask(h.text);
        else if (before === "name") {
          await speak(latest.current.t("chat.talk.yes"));
          if (is("name")) go("question");
        }
      })
      .catch(() => {
        stop();
        setProblem("chat.talk.failed");
      });
  };

  // an operation: she asks aloud; はい / いいえ is said or pressed
  const cardId = on ? conv.question?.id : undefined;
  useEffect(() => {
    const q = latest.current.conv.question;
    if (!cardId || !q) return;
    const { t: tr, lang: l } = latest.current;
    const what = WITH_NUMBER.includes(q.command) ? localText(q.text, l) : `${tr(`chat.operation.${q.command}`)}${l === "ja" ? "、" : "."}`;
    void speak(`${what} ${tr("chat.talk.mayI")}`);
  }, [cardId, speak]);

  // the voice was switched off, or it ended
  const voice = conv.status?.voice;
  useEffect(() => {
    if (voice && voice !== "ready" && now.current !== "off") stop();
  }, [voice, stop]);
  useEffect(() => hush, [hush]);
  const forgetProblem = useCallback(() => setProblem(null), []);
  return { phase, on, problem, start, stop, hush, forgetProblem };
}
