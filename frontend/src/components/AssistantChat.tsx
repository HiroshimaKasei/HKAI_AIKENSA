// The AI assistant あい-ちゃん (設定 → アシスタント): her button at the bottom of the menu and the chat itself, shown in a
// floating window (AssistantFloat.tsx). Nothing is here while she is off.
import { ActionIcon, Alert, Button, Chip, CloseButton, Group, Loader, ScrollArea, Stack, Text, Textarea, Tooltip } from "@mantine/core";
import { IconArrowRight, IconDatabaseSearch, IconMessagePlus, IconPinned, IconPinnedOff, IconPlayerStopFilled, IconSend } from "@tabler/icons-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type KeyboardEvent, type PointerEventHandler, useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router-dom";

import { ApiError, api, askAssistant, type AssistantEvent } from "@/api/client";
import { AiChan, type Mood } from "@/components/AiChan";
import { useNewEvents } from "@/hooks/useProduction";
import { uiLang } from "@/i18n";

interface Turn {
  question: string;
  text: string;
  state: string | null; // reading / looking / thinking while it works
  waiting: boolean; // an inspection runs: the answer goes on after it
  looked: string[]; // commands it looked up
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

export function AssistantButton({ open, onClick }: { open: boolean; onClick: () => void }) {
  const { t } = useTranslation();
  return (
    <Button
      fullWidth
      size="md"
      mb="sm"
      justify="flex-start"
      variant={open ? "filled" : "light"}
      leftSection={<AiChan size={28} />}
      onClick={onClick}
      aria-expanded={open}
    >
      {t("chat.open")}
    </Button>
  );
}

interface ChatProps {
  open: boolean;
  onClose: () => void;
  mood: Mood;
  onMood: (mood: Mood) => void; // what she does now: thinking, talking
  drag: PointerEventHandler<HTMLElement>; // the title moves the window
  still: boolean;
  setStill: (still: boolean) => void;
}

export function AssistantChat({ open, onClose, mood, onMood, drag, still, setStill }: ChatProps) {
  const { t, i18n } = useTranslation();
  const { pathname } = useLocation();
  const status = useAssistantStatus();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [think, setThink] = useState(false);
  const [busy, setBusy] = useState(false);
  const talk = useRef(newId());
  const abort = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const view = useRef<HTMLDivElement>(null);
  const follow = useRef(true); // the list follows the answer until someone scrolls up

  useEffect(() => {
    if (open) input.current?.focus(); // only when a person opened it, never by itself
  }, [open]);
  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    if (follow.current) view.current?.scrollTo({ top: view.current.scrollHeight });
  }, [turns]);

  const last = turns[turns.length - 1];
  const now: Mood = !busy ? "idle" : last?.waiting ? "wait" : last?.text ? "talk" : "think";
  useEffect(() => onMood(now), [now, onMood]);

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
    else if (ev.type === "page")
      patch((x) => ({ pages: [...x.pages.filter((p) => p.page !== ev.page), { page: ev.page, path: ev.path }] }));
    else if (ev.type === "stopped") patch(() => ({ note: "chat.stopped" }));
    else if (ev.type === "error") patch(() => ({ error: ev.message }));
    else if (ev.type === "done") patch(() => ({ note: ev.empty ? "chat.empty" : ev.held_back ? "chat.heldBack" : null }));
  };

  const send = async (question: string) => {
    const q = question.trim();
    if (!q || busy) return;
    setText("");
    setBusy(true);
    follow.current = true;
    const empty = { text: "", state: "reading", waiting: false, looked: [], pages: [], note: null, error: null };
    setTurns((all) => [...all, { question: q, ...empty }]);
    const ctl = (abort.current = new AbortController());
    const body = {
      conversation: talk.current,
      question: q,
      language: uiLang(i18n.language),
      page: pageName(pathname),
      think: think || null,
    };
    try {
      await askAssistant(body, ctl.signal, onEvent);
    } catch (e) {
      if (ctl.signal.aborted) patch(() => ({ note: "chat.stopped" }));
      else if (e instanceof ApiError && e.status === 409 && REFUSED.includes(e.message))
        patch(() => ({ note: `chat.refused.${e.message}` }));
      else patch(() => ({ error: e instanceof Error ? e.message : String(e) }));
    } finally {
      patch(() => ({ state: null, waiting: false }));
      setBusy(false);
      if (document.activeElement === document.body) input.current?.focus();
    }
  };
  const restart = () => {
    abort.current?.abort();
    void api.forgetLocalAi(talk.current).catch(() => undefined);
    talk.current = newId();
    setTurns([]);
    input.current?.focus();
  };
  const onKey = (e: KeyboardEvent) => {
    // Enter also confirms a word of the Japanese input: that Enter must not send
    if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return;
    e.preventDefault();
    void send(text);
  };

  const ready = status?.state === "ready";
  const examples = t("chat.examples", { returnObjects: true }) as string[];
  return (
    <Stack
      h="100%"
      gap="xs"
      p="sm"
      onKeyDown={(e) => e.key === "Escape" && !e.nativeEvent.isComposing && onClose()} // not the Esc of the Japanese input
    >
      <Group justify="space-between" wrap="nowrap" className="aichan-bar" onPointerDown={drag}>
        <Group gap="xs" wrap="nowrap">
          <AiChan size={52} mood={mood} />
          <Text fw={700} size="lg">
            {t("chat.title")}
          </Text>
        </Group>
        <Group gap={4} wrap="nowrap" data-nodrag>
          <Tooltip label={t(still ? "chat.roam" : "chat.still")}>
            <ActionIcon variant="subtle" size="lg" aria-label={t(still ? "chat.roam" : "chat.still")} onClick={() => setStill(!still)}>
              {still ? <IconPinnedOff size={20} /> : <IconPinned size={20} />}
            </ActionIcon>
          </Tooltip>
          <Tooltip label={t("chat.new")}>
            <ActionIcon variant="subtle" size="lg" aria-label={t("chat.new")} onClick={restart} disabled={!turns.length}>
              <IconMessagePlus size={20} />
            </ActionIcon>
          </Tooltip>
          <CloseButton size="lg" aria-label={t("chat.close")} onClick={onClose} />
        </Group>
      </Group>
      <ScrollArea
        flex={1}
        mih={0}
        viewportRef={view}
        type="auto"
        offsetScrollbars
        onScrollPositionChange={() => {
          const v = view.current;
          if (v) follow.current = v.scrollHeight - v.scrollTop - v.clientHeight < 60;
        }}
      >
        {!turns.length && (
          <Stack gap="xs">
            <Text size="sm">{t("chat.hello")}</Text>
            {examples.map((x) => (
              <Button
                key={x}
                variant="default"
                justify="flex-start"
                h="auto"
                py={8}
                styles={{ label: { whiteSpace: "normal", textAlign: "left" } }}
                disabled={!ready}
                onClick={() => void send(x)}
              >
                {x}
              </Button>
            ))}
          </Stack>
        )}
        <Stack gap="md" aria-live="polite">
          {turns.map((turn, i) => (
            <TurnView key={i} turn={turn} />
          ))}
        </Stack>
      </ScrollArea>
      {status && !ready && (
        <Alert color={status.state === "starting" ? "blue" : "orange"} p="xs">
          {status.state === "starting"
            ? t("chat.refused.starting")
            : t(status.error?.code === "memory" ? "chat.noMemory" : "chat.refused.error")}
        </Alert>
      )}
      <Textarea
        ref={input}
        value={text}
        onChange={(e) => setText(e.currentTarget.value)}
        onKeyDown={onKey}
        placeholder={t("chat.placeholder")}
        aria-label={t("chat.placeholder")}
        autosize
        minRows={2}
        maxRows={5}
        maxLength={1000}
      />
      <Group justify="space-between" wrap="nowrap">
        <Tooltip label={t("chat.thinkHelp")} multiline w={300}>
          <div>
            <Chip size="sm" checked={think} onChange={setThink}>
              {t("chat.think")}
            </Chip>
          </div>
        </Tooltip>
        {busy ? (
          <Button color="gray" leftSection={<IconPlayerStopFilled size={16} />} onClick={() => abort.current?.abort()}>
            {t("chat.stop")}
          </Button>
        ) : (
          <Button leftSection={<IconSend size={16} />} disabled={!ready || !text.trim()} onClick={() => void send(text)}>
            {t("chat.send")}
          </Button>
        )}
      </Group>
      <Text size="xs" c="dimmed" lh={1.3}>
        {t("chat.careful")}
      </Text>
    </Stack>
  );
}

function TurnView({ turn }: { turn: Turn }) {
  const { t } = useTranslation();
  const doing = turn.waiting ? "waiting" : turn.state && (!turn.text || turn.state !== "reading") ? turn.state : null;
  return (
    <Stack gap={6}>
      <Text
        size="sm"
        px="sm"
        py={6}
        bg="var(--mantine-primary-color-light)"
        style={{ alignSelf: "flex-end", maxWidth: "90%", borderRadius: 10, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
      >
        {turn.question}
      </Text>
      {turn.looked.length > 0 && (
        <Group gap={4} wrap="nowrap" align="flex-start" c="dimmed">
          <IconDatabaseSearch size={16} style={{ flexShrink: 0, marginTop: 3 }} />
          <Text size="xs">
            {t("chat.looked", { what: turn.looked.map((c) => t(`chat.lookup.${c}`)).join(t("chat.comma")) })}
          </Text>
        </Group>
      )}
      {turn.text && (
        <Text size="sm" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
          {turn.text.trim()}
        </Text>
      )}
      {doing && (
        <Group gap="xs">
          <Loader size="xs" />
          <Text size="sm" c="dimmed">
            {t(`chat.state.${doing}`)}
          </Text>
        </Group>
      )}
      {turn.pages.map((p) => (
        <Button
          key={p.page}
          component={Link}
          to={p.path}
          variant="light"
          size="sm"
          style={{ alignSelf: "flex-start" }}
          rightSection={<IconArrowRight size={16} />}
        >
          {t(`chat.page.${p.page}`)}
        </Button>
      ))}
      {turn.note && (
        <Text size="xs" c="dimmed">
          {t(turn.note)}
        </Text>
      )}
      {turn.error && (
        <Text size="sm" c="red">
          {t("chat.failed", { why: turn.error })}
        </Text>
      )}
    </Stack>
  );
}
