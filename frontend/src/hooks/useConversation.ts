// The conversation with あい-ちゃん: one for typing (AssistantChat.tsx) and talking (useTalking.ts).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation } from "react-router-dom";

import { ApiError, api, askAssistant, type AssistantEvent } from "@/api/client";
import { usePendingQuestion } from "@/components/AgentCard";
import { useNewEvents } from "@/hooks/useProduction";
import { uiLang } from "@/i18n";

export interface Turn {
  question: string;
  text: string;
  state: string | null; // reading / looking / thinking / asking while it works
  waiting: boolean; // an inspection runs: the answer goes on after it
  looked: string[]; // commands it looked up
  operated: { command: string; result: string }[]; // what became of each operation, told by the program
  pages: { page: string; path: string }[];
  note: string | null; // i18n key under the answer
  error: string | null;
}

/** The open page as the assistant knows it (see PAGES in assistant/local/tools.py). */
const PAGE: [string, string][] = [
  ["/daily-check", "daily_check"],
  ["/parts", "select_part"],
  ["/inspection", "inspection"],
  ["/results", "results"],
  ["/help", "manual"],
];
const pageName = (path: string) =>
  path === "/" ? "dashboard" : (PAGE.find(([p]) => path.startsWith(p))?.[1] ?? "engineer_page");
const newId = () => `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
const REFUSED = ["off", "starting", "busy", "error"];

export function useAssistantStatus() {
  const qc = useQueryClient();
  useNewEvents((ev) => {
    if (ev.type.startsWith("local_ai.")) void qc.invalidateQueries({ queryKey: ["localAi"] });
  });
  return useQuery({ queryKey: ["localAi", "status"], queryFn: api.localAiStatus, refetchInterval: 30000 }).data;
}

export type Conversation = ReturnType<typeof useConversation>;

export function useConversation() {
  const { i18n } = useTranslation();
  const { pathname } = useLocation();
  const status = useAssistantStatus();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const talk = useRef(newId());
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const pending = usePendingQuestion(busy && !!status?.operate);
  const question = busy && pending?.own ? pending : null; // her open はい / いいえ

  const patch = useCallback(
    (change: (turn: Turn) => Partial<Turn>) =>
      setTurns((all) => all.map((turn, i) => (i === all.length - 1 ? { ...turn, ...change(turn) } : turn))),
    [],
  );

  const onEvent = (ev: AssistantEvent) => {
    if (ev.type === "text") patch((x) => ({ text: x.text + ev.text, waiting: false }));
    else if (ev.type === "clear") patch(() => ({ text: "" }));
    else if (ev.type === "state") patch(() => ({ state: ev.state }));
    else if (ev.type === "waiting") patch(() => ({ waiting: ev.on }));
    else if (ev.type === "looked_up")
      patch((x) => ({ looked: x.looked.includes(ev.command) ? x.looked : [...x.looked, ev.command] }));
    else if (ev.type === "operated")
      patch((x) => ({ operated: [...x.operated, { command: ev.command, result: ev.result }], state: "reading" }));
    else if (ev.type === "page")
      patch((x) => ({ pages: [...x.pages.filter((p) => p.page !== ev.page), { page: ev.page, path: ev.path }] }));
    else if (ev.type === "stopped") patch(() => ({ note: "chat.stopped" }));
    else if (ev.type === "error") patch(() => ({ error: ev.message }));
    else if (ev.type === "done") patch(() => ({ note: ev.empty ? "chat.empty" : ev.held_back ? "chat.heldBack" : null }));
  };

  /** ``listener``: gets every event, to read the answer aloud. ``spoken``: a spoken question gets a short answer. */
  const send = async (text: string, think = false, listener?: (ev: AssistantEvent) => void, spoken = false) => {
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true);
    const empty = { text: "", state: "reading", waiting: false, looked: [], operated: [], pages: [], note: null, error: null };
    setTurns((all) => [...all, { question: q, ...empty }]);
    const ctl = (abort.current = new AbortController());
    const body = {
      conversation: talk.current,
      question: q,
      language: uiLang(i18n.language),
      page: pageName(pathname),
      think: think || null,
      spoken,
    };
    try {
      await askAssistant(body, ctl.signal, (ev) => {
        onEvent(ev);
        listener?.(ev);
      });
    } catch (e) {
      if (ctl.signal.aborted) patch(() => ({ note: "chat.stopped" }));
      else if (e instanceof ApiError && e.status === 409 && REFUSED.includes(e.message))
        patch(() => ({ note: `chat.refused.${e.message}` }));
      else patch(() => ({ error: e instanceof Error ? e.message : String(e) }));
    } finally {
      patch(() => ({ state: null, waiting: false }));
      setBusy(false);
    }
  };
  const restart = () => {
    abort.current?.abort();
    void api.forgetLocalAi(talk.current).catch(() => undefined);
    talk.current = newId();
    setTurns([]);
  };
  return { status, turns, busy, question, send, restart, stop: () => abort.current?.abort() };
}
