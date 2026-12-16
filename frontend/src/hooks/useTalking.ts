// Talking with あい-ちゃん, without a window: the microphone is open after a click on the symbol beside her, but she only
// answers when she is called by her name (「あいーちゃん、今日は何本検査した？」, or 「あいーちゃん」 and then the question).
// Typed questions are read aloud too (no microphone needed) until the speaker in her window is switched off.
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type AssistantEvent, listenLocalAi, speakLocalAi } from "@/api/client";
import type { Conversation } from "@/hooks/useConversation";
import { useMicrophone } from "@/hooks/useMicrophone";
import { playVoice, stopVoice, useSounding, wakeSpeaker } from "@/hooks/voicePlayer";
import { localText, uiLang } from "@/i18n";

/** name = waits for her name; question = she was called; answer = busy with it; speak = she still talks. */
export type Phase = "off" | "opening" | "name" | "question" | "answer" | "speak";
const QUESTION_MS = 10000; // after her name alone: so long she listens without it
// orders with a number: she reads the whole question, so a misheard number is noticed. The others she asks shortly.
const WITH_NUMBER = ["select_part", "set_employee_number", "set_ppms", "adjust_finished_count", "set_finished_count"];
const MOST = 8; // sentences read aloud; the rest stands in the bubble
const ALOUD = "aikensa.aichan.aloud";

interface Player {
  queue: Promise<ArrayBuffer | null>[]; // asked for at once, so there is no gap between sentences
  run: number; // counts up when she is told to be quiet
  running: boolean;
}

/** The browser runs on the station PC itself (others may not use the microphone; a PC without one is fine). */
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
  const sounding = useSounding();
  const [aloud, setAloudState] = useState(() => localStorage.getItem(ALOUD) !== "0");
  const [reading, setReading] = useState(false); // a typed answer is being read, or will be
  const loud = aloud && canTalk() && conv.status?.voice === "ready";
  const latest = useRef({ conv, lang, t });
  latest.current = { conv, lang, t };

  const hear = useRef<(sound: ArrayBuffer) => void>(() => undefined);
  const { open, close, deaf } = useMicrophone((sound) => hear.current(sound));

  // -- her voice: sentences are read one after the other; meanwhile she hears nothing (not herself either)
  const player = useRef<Player>({ queue: [], run: 0, running: false });
  const hush = useCallback(() => {
    player.current.run++;
    player.current.queue = [];
    stopVoice();
  }, []);
  const asked = useRef(0); // counts up with every question, and when a person tells her to be quiet
  const quiet = useCallback(() => {
    asked.current++;
    setReading(false);
    hush();
  }, [hush]);
  const speak = useCallback(
    async (text: string) => {
      const p = player.current;
      const { lang: l } = latest.current;
      for (const x of l === "ja" ? pieces(text) : [text]) p.queue.push(speakLocalAi(x, l).catch(() => null));
      if (p.running) return;
      p.running = deaf.current = true;
      do {
        for (let next = p.queue.shift(); next !== undefined; next = p.queue.shift()) {
          const run = p.run;
          const wav = await next;
          if (wav && run === p.run) await playVoice(wav).catch(() => undefined);
        }
        await wait(250); // the echo in the room
      } while (p.queue.length);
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
      await wakeSpeaker();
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

  /** ``typed``: written in her window; it may be asked without the microphone. */
  const ask = async (text: string, typed = false, think = false) => {
    const { conv: c } = latest.current;
    if (typed && (c.busy || !text.trim())) return;
    const mic = !is("off");
    if (typed) {
      quiet(); // the answer before
      if (!mic && !loud) return c.send(text, think);
      void wakeSpeaker();
      setReading(true);
    }
    if (mic) go("answer");
    const id = ++asked.current;
    const over = () => id !== asked.current || (mic && is("off")); // not a word more of this answer
    let said = 0;
    let failed = true;
    const listener = (ev: AssistantEvent) => {
      if (over()) return;
      if (ev.type === "text" && ev.text.trim() && said++ < MOST) void speak(ev.text.trim());
      else if (ev.type === "clear") {
        hush();
        said = 0;
      } else if (ev.type === "done") failed = ev.empty;
      else if (ev.type === "stopped") failed = false;
    };
    await c.send(text, think, listener, !typed);
    if (!over() && failed && !typed) void speak(latest.current.t("chat.talk.sorry"));
    if (mic && !is("off")) go("speak");
    while (player.current.running) await wait(100);
    if (id === asked.current) setReading(false);
    if (is("speak")) go("name");
  };
  const setAloud = (v: boolean) => {
    localStorage.setItem(ALOUD, v ? "1" : "0");
    setAloudState(v);
    if (!v) quiet();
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
  const cardId = on || loud ? conv.question?.id : undefined;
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
  // a sound from elsewhere (声を試す): she does not listen to herself
  useEffect(() => {
    if (sounding) deaf.current = true;
    else if (!player.current.running) {
      const timer = setTimeout(() => (deaf.current = player.current.running), 250);
      return () => clearTimeout(timer);
    }
  }, [sounding, deaf]);
  const forgetProblem = useCallback(() => setProblem(null), []);
  const typed = (text: string, think: boolean) => ask(text, true, think);
  return { phase, on, problem, start, stop, quiet, forgetProblem, typed, aloud, setAloud, loud, reading, sounding };
}

export type Talking = ReturnType<typeof useTalking>;
