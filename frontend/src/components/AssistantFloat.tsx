// あい-ちゃん on the screen: she floats over the pages and looks for free places, a click opens her chat in a floating
// window. She never stays on text, fields, buttons or pictures, and stands still with her eye closed while an inspection runs.
// On the pages with a live picture (data-keep-clear) nothing of her covers it: not she, not her way, bubble or window.
// The symbol beside her starts the talking mode (useTalking.ts): what was said and her answer stand in a bubble then.
// At the start she sleeps on the left, wakes up and flies off; now and then she plays an animation or puts on another
// outfit (aichan/: 60 of each, the days of an event have their own), and after a long time without anybody at the PC she
// flies back to the left and sleeps until somebody comes.
import { ActionIcon, CloseButton, Group, Paper, ScrollArea, Stack, Text, Tooltip } from "@mantine/core";
import { IconMicrophone, IconMicrophoneOff, IconPlayerStopFilled } from "@tabler/icons-react";
import { type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import { useLocation } from "react-router-dom";

import { AgentQuestion } from "@/components/AgentCard";
import { AiChan, type Mood } from "@/components/AiChan";
import { type Action, ACTIONS, actionById } from "@/components/aichan/actions";
import { pickAction } from "@/components/aichan/calendar";
import { changeOutfit, getLook, outfitDue, setLook, useLook as useWearing } from "@/components/aichan/look";
import { AssistantChat, MIC_SLOT, TurnView } from "@/components/AssistantChat";
import { type Conversation, useConversation } from "@/hooks/useConversation";
import { useNewEvents, useProduction } from "@/hooks/useProduction";
import { canTalk, useTalking } from "@/hooks/useTalking";
import { holdVoice } from "@/hooks/voicePlayer";

interface Point {
  x: number;
  y: number;
}
interface Box extends Point {
  w: number;
  h: number;
}

const SIZE = 92;
const HEIGHT = SIZE * 1.2;
const NEAR = 220; // px: she does not fly away from a hand that comes to press her
const GAP = 8; // px to the edge of the screen
const STEP = 18; // px between the points looked at: less than a line of text
const STAY_MS = { min: 9000, max: 18000 };
const WINDOW: Box = { x: -1, y: -1, w: 420, h: 580 };
const LIVE = /^\/(inspection|daily-check)/; // pages with the live picture: her window opens over the menu there
const MENU_W = 272; // px: the menu, as far as it can be covered
const NAP_MS = 6000; // at the start she sleeps this long
const DOZE_MS = 10 * 60 * 1000; // nobody touched the PC this long: she flies to the left and sleeps
const ACT_MS = { min: 25000, max: 70000 }; // between two animations
const ROOM = 70; // px around her free of the live picture before she plays an animation
const WAKE = actionById("wake") as Action;
const CHANGE = actionById("change") as Action;
const KEY = { window: "aikensa.aichan.window", live: "aikensa.aichan.window.live", still: "aikensa.aichan.still", place: "aikensa.aichan.place" };

function load<T>(key: string, fallback: T): T {
  try {
    return (JSON.parse(localStorage.getItem(key) ?? "null") as T | null) ?? fallback;
  } catch {
    return fallback;
  }
}
const save = (key: string, value: unknown) => localStorage.setItem(key, JSON.stringify(value));
const clamp = (v: number, max: number) => Math.round(Math.max(GAP, Math.min(v, max - GAP)));
const inside = (p: Point, w: number, h: number): Point => ({
  x: clamp(p.x, window.innerWidth - w),
  y: clamp(p.y, window.innerHeight - h),
});

const BUSY = "button,a,input,textarea,select,label,table,img,canvas,svg,video,[role],[data-keep-clear],[data-aichan]";
/** Nothing to read or press at this point (she herself does not count). */
function freePoint(x: number, y: number): boolean {
  const el = document.elementsFromPoint(x, y).find((e) => !e.closest(".aichan-roam"));
  if (!el) return false;
  const near = el.closest(BUSY);
  // a page or a scroll area has a role too, but it is only the background
  if (near && !near.matches("main,nav,header,[role=presentation],[role=tabpanel]")) return false;
  return ![...el.childNodes].some((n) => n.nodeType === Node.TEXT_NODE && n.textContent?.trim());
}
function freePlace(p: Point): boolean {
  for (let y = p.y - GAP + 1; y <= p.y + HEIGHT; y += STEP)
    for (let x = p.x - GAP + 1; x < p.x + SIZE + GAP; x += STEP) if (!freePoint(x, y)) return false;
  return true;
}
/** Does the way there cross the verdict, the counters, the 検査 button or the picture? */
function freeWay(a: Point, b: Point): boolean {
  const boxes = [...document.querySelectorAll("[data-keep-clear]")].map((e) => e.getBoundingClientRect());
  for (let i = 0; i <= 20; i++) {
    const x = a.x + ((b.x - a.x) * i) / 20;
    const y = a.y + ((b.y - a.y) * i) / 20;
    if (boxes.some((r) => x < r.right && x + SIZE > r.left && y < r.bottom && y + HEIGHT > r.top)) return false;
  }
  return true;
}
const onPicture = (p: Point) => !freeWay(p, p);
/** Room around her for an animation: what flies around her never comes over the live picture. */
function roomAround(p: Point): boolean {
  return ![...document.querySelectorAll("[data-keep-clear]")].some((e) => {
    const r = e.getBoundingClientRect();
    return p.x - ROOM < r.right && p.x + SIZE + ROOM > r.left && p.y - ROOM < r.bottom && p.y + HEIGHT + ROOM > r.top;
  });
}
/** ``fly``: the way there is free; else she leaves here and appears there. */
function newPlace(from: Point, far: boolean): { to: Point; fly: boolean } | null {
  let spare: Point | null = null;
  for (let i = 0; i < 160; i++) {
    // near her, or anywhere; never a point outside moved to the edge, or she would always end in a corner
    const p =
      far || i % 2
        ? { x: Math.random() * window.innerWidth, y: Math.random() * window.innerHeight }
        : { x: from.x + (Math.random() - 0.5) * 840, y: from.y + (Math.random() - 0.5) * 840 };
    const q = inside(p, SIZE, HEIGHT);
    if (Math.abs(q.x - p.x) > SIZE || Math.abs(q.y - p.y) > HEIGHT) continue;
    if (Math.hypot(q.x - from.x, q.y - from.y) < SIZE) continue;
    if (!freePlace(q)) continue;
    if (freeWay(from, q)) return { to: q, fly: true };
    spare ??= q;
  }
  return far && spare ? { to: spare, fly: false } : null;
}

/** Drags something by the pointer; a press without a movement stays a click. */
function useDrag(start: () => Point, move: (p: Point) => void, end: (moved: boolean) => void) {
  return (e: ReactPointerEvent<HTMLElement>) => {
    if (e.button !== 0 || (e.target as HTMLElement).closest("[data-nodrag]")) return;
    const from = start();
    const { clientX, clientY, pointerId } = e;
    const el = e.currentTarget;
    let moved = false;
    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - clientX;
      const dy = ev.clientY - clientY;
      if (!moved && Math.hypot(dx, dy) < 6) return;
      if (!moved) el.setPointerCapture(pointerId);
      moved = true;
      move({ x: from.x + dx, y: from.y + dy });
    };
    const onEnd = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onEnd);
      window.removeEventListener("pointercancel", onEnd);
      end(moved);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onEnd);
    window.addEventListener("pointercancel", onEnd);
  };
}

/** Her eye follows the mouse. */
function useLook() {
  const eye = useRef<SVGGElement>(null);
  useEffect(() => {
    let frame = 0;
    const look = (e: PointerEvent) => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const r = eye.current?.ownerSVGElement?.getBoundingClientRect();
        if (!r || !eye.current) return;
        const dx = e.clientX - (r.left + r.width / 2);
        const dy = e.clientY - (r.top + r.height * 0.44);
        const far = Math.hypot(dx, dy) || 1;
        const k = Math.min(1, far / 120) / far;
        eye.current.style.transform = `translate(${(dx * k * 6).toFixed(1)}px, ${(dy * k * 6).toFixed(1)}px)`;
      });
    };
    window.addEventListener("pointermove", look, { passive: true });
    return () => {
      window.removeEventListener("pointermove", look);
      cancelAnimationFrame(frame);
    };
  }, []);
  return eye;
}

export function AssistantFloat({ open, setOpen }: { open: boolean; setOpen: (open: boolean) => void }) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const conv = useConversation();
  const { status } = conv;
  const talk = useTalking(conv);
  const live = LIVE.test(pathname);
  const [inspecting, setInspecting] = useState(false);
  const { data: prod } = useProduction();
  useEffect(() => setInspecting(prod?.state === "busy"), [prod?.state]);
  useNewEvents((ev) => {
    if (ev.type === "production.state") setInspecting(ev.data.state === "busy");
  });
  useEffect(() => holdVoice(inspecting), [inspecting]);
  const [still, setStill] = useState(() =>
    load(KEY.still, window.matchMedia("(prefers-reduced-motion: reduce)").matches),
  );
  const last = conv.turns[conv.turns.length - 1];
  // while she reads aloud her mouth opens only with the sound
  const aloud = talk.reading || talk.phase === "answer" || talk.phase === "speak";
  const doing: Mood = !conv.busy ? "idle" : last?.waiting ? "wait" : last?.text ? (aloud ? "idle" : "talk") : "think";
  const mood: Mood = inspecting
    ? "wait"
    : status && status.state !== "ready"
      ? "sleep"
      : talk.sounding
        ? "talk"
        : talk.phase === "question" || (talk.on && conv.question)
          ? "listen"
          : doing;
  const talkButton = canTalk() && status && status.voice !== "off" && (
    <Tooltip label={t(talk.on ? "chat.talk.off" : status.voice === "ready" ? "chat.talk.on" : "chat.talk.notReady")}>
      <ActionIcon
        className="aichan-mic"
        data-on={talk.on || undefined}
        radius="xl"
        size={34}
        variant={talk.on ? "filled" : "default"}
        color="green"
        loading={talk.phase === "opening"}
        disabled={!talk.on && status.voice !== "ready"}
        aria-label={t(talk.on ? "chat.talk.off" : "chat.talk.on")}
        aria-pressed={talk.on}
        onClick={() => (talk.on ? talk.stop() : void talk.start())}
      >
        {talk.on || status.voice === "ready" ? <IconMicrophone size={20} /> : <IconMicrophoneOff size={20} />}
      </ActionIcon>
    </Tooltip>
  );
  const bubble = useBubble(conv, talk);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const canSpeak = !!talkButton;
  useEffect(() => setSlot(document.getElementById(MIC_SLOT)), [canSpeak, pathname]);

  return (
    <>
      {slot && talkButton && createPortal(talkButton, slot)}
      {!open && (
        <Roaming
          mood={mood}
          still={still || !!bubble}
          page={pathname}
          label={t("chat.open")}
          onClick={() => setOpen(true)}
          talkButton={talkButton}
          bubble={bubble}
        />
      )}
      <ChatWindow key={live ? "live" : "page"} live={live} open={open}>
        {(drag) => (
          <AssistantChat
            open={open}
            onClose={() => setOpen(false)}
            mood={mood}
            conv={conv}
            talk={talk}
            talkButton={talkButton}
            drag={drag}
            still={still}
            setStill={(v) => {
              setStill(v);
              save(KEY.still, v);
            }}
          />
        )}
      </ChatWindow>
    </>
  );
}

/** What she shows without her window: how to call her, the last question and answer, a はい / いいえ. It goes by itself. */
function useBubble(conv: Conversation, talk: ReturnType<typeof useTalking>): ReactNode {
  const { t } = useTranslation();
  const { turns, busy, question } = conv;
  const { phase, problem, forgetProblem } = talk;
  const count = turns.length;
  const [seen, setSeen] = useState(0); // the answers up to this one are not shown any more
  const [hint, setHint] = useState(false);
  const view = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (phase !== "name") return;
    setHint(true); // just switched on, or an answer is over: how to call her
    const timer = setTimeout(() => {
      setHint(false);
      setSeen(count);
    }, 9000);
    return () => clearTimeout(timer);
  }, [phase, count]);
  useEffect(() => {
    if (!problem) return;
    const timer = setTimeout(forgetProblem, 12000);
    return () => clearTimeout(timer);
  }, [problem, forgetProblem]);
  const last = talk.on && count > seen ? turns[count - 1] : null;
  useEffect(() => {
    view.current?.scrollTo({ top: view.current.scrollHeight }); // returns a promise in new browsers: not for React
  }, [last, question]);

  const state = phase === "question" ? "chat.talk.listening" : phase === "name" && hint ? "chat.talk.call" : null;
  if (!problem && !question && !last && !state) return null;
  return (
    <Stack gap="xs">
      <Group justify="space-between" wrap="nowrap" align="flex-start">
        <Text size="sm" fw={700} c={problem ? "red" : phase === "question" ? "green" : undefined}>
          {t(problem ?? state ?? "chat.title")}
        </Text>
        {busy || phase === "speak" ? (
          <ActionIcon
            variant="light"
            color="gray"
            aria-label={t("chat.stop")}
            title={t("chat.stop")}
            onClick={() => {
              talk.quiet();
              conv.stop();
            }}
          >
            <IconPlayerStopFilled size={16} />
          </ActionIcon>
        ) : (
          <CloseButton
            aria-label={t("chat.close")}
            onClick={() => {
              setSeen(count);
              setHint(false);
              forgetProblem();
            }}
          />
        )}
      </Group>
      {(last || question) && (
        <ScrollArea.Autosize mah={340} type="auto" offsetScrollbars viewportRef={view}>
          <Stack gap="xs">
            {last && <TurnView turn={last} />}
            {question && <AgentQuestion key={question.id} q={question} />}
          </Stack>
        </ScrollArea.Autosize>
      )}
    </Stack>
  );
}

interface RoamingProps {
  mood: Mood;
  still: boolean;
  page: string;
  label: string;
  onClick: () => void;
  talkButton: ReactNode;
  bubble: ReactNode;
}

function Roaming(p: RoamingProps) {
  const home = () => ({ x: 94, y: window.innerHeight - HEIGHT - 130 }); // the empty part of the menu
  const look = useWearing();
  // asleep (the start or nobody at the PC): on the left; else where she was
  const [at, setAt] = useState<Point>(() =>
    inside(getLook().phase === "awake" ? load<Point>(KEY.place, home()) : home(), SIZE, HEIGHT),
  );
  const [act, setAct] = useState<Action | null>(null);
  const acting = useRef(false);
  acting.current = !!act;
  const [flyMs, setFlyMs] = useState(0);
  const [gone, setGone] = useState(false); // for a moment: she changes her place without flying
  const [lean, setLean] = useState(0); // degrees: she bends into the direction she flies to
  const [away, setAway] = useState(false); // no free place on this page: she waits behind the button of the menu
  const here = useRef(at);
  const dragged = useRef(false);
  const button = useRef<HTMLDivElement>(null);
  const mouse = useRef<Point>({ x: -9999, y: -9999 });
  const next = useRef(0);
  const eye = useLook();
  const { still } = p;
  const stop = p.mood === "wait";

  const go = useCallback((to: Point, ms: number) => {
    setLean(ms ? Math.max(-16, Math.min(16, (to.x - here.current.x) / 14)) : 0);
    here.current = to;
    setFlyMs(ms);
    setAt(to);
    save(KEY.place, to);
  }, []);
  useEffect(() => {
    if (!flyMs) return;
    const upright = setTimeout(() => setLean(0), flyMs * 0.6); // before she arrives
    const timer = setTimeout(() => setFlyMs(0), flyMs);
    return () => {
      clearTimeout(upright);
      clearTimeout(timer);
    };
  }, [at, flyMs]);

  // ---- asleep, waking up, an animation now and then, another outfit, asleep again ----
  const flying = flyMs > 0;
  const play = useCallback((a: Action, then?: () => void) => {
    setAct(a);
    setTimeout(() => {
      setAct((now) => (now === a ? null : now));
      then?.();
    }, a.ms);
  }, []);
  const busyMood = p.mood === "listen" || p.mood === "think" || p.mood === "talk";
  const wake = useCallback(
    (dressAgain: boolean) => {
      if (getLook().phase !== "nap") return;
      if (dressAgain) changeOutfit(); // after a long sleep another outfit
      setLook({ phase: "wake" });
      play(WAKE, () => {
        setLook({ phase: "awake", woke: true });
        next.current = 0; // and off she flies
        nextAct.current = Date.now() + 15000;
      });
    },
    [play],
  );
  const lastSeen = useRef(Date.now()); // somebody moved the mouse or typed
  const nextAct = useRef(Date.now() + 15000);
  useEffect(() => {
    const seen = () => (lastSeen.current = Date.now());
    const opts = { passive: true, capture: true };
    window.addEventListener("pointermove", seen, opts);
    window.addEventListener("pointerdown", seen, opts);
    window.addEventListener("keydown", seen, opts);
    return () => {
      window.removeEventListener("pointermove", seen, opts);
      window.removeEventListener("pointerdown", seen, opts);
      window.removeEventListener("keydown", seen, opts);
    };
  }, []);
  useEffect(() => {
    if (look.phase !== "nap" || stop) return;
    const since = Date.now();
    if (busyMood) return wake(false); // she is asked something
    const first = !getLook().woke; // the sleep since the window opened
    const timer = setInterval(() => {
      // at the start she sleeps a while whatever happens; later somebody coming wakes her
      if (first ? Date.now() > since + NAP_MS : lastSeen.current > since + 1000) wake(!first);
    }, 500);
    return () => clearInterval(timer);
  }, [look.phase, stop, busyMood, wake]);
  useEffect(() => {
    if (stop || p.mood !== "idle") setAct((a) => (a === WAKE ? a : null)); // an inspection or a question: no animation
  }, [stop, p.mood]);
  useEffect(() => {
    if (look.phase !== "awake" || stop) return;
    const timer = setInterval(() => {
      if (acting.current || flying || dragged.current || document.hidden || p.mood !== "idle") return;
      if (Date.now() - lastSeen.current > DOZE_MS && !p.bubble) {
        // nobody here: back to the left, to sleep
        const to = inside(home(), SIZE, HEIGHT);
        const from = here.current;
        if (!still && (to.x !== from.x || to.y !== from.y)) {
          const ms = freeWay(from, to) ? Math.round(Math.min(6500, 1300 + Math.hypot(to.x - from.x, to.y - from.y) * 6)) : 0;
          go(to, ms);
          setTimeout(() => setLook({ phase: "nap" }), ms + 400);
        } else setLook({ phase: "nap" });
        return;
      }
      if (outfitDue()) {
        play(CHANGE);
        setTimeout(() => changeOutfit(), CHANGE.ms * 0.45);
        return;
      }
      if (still || Date.now() < nextAct.current || !roomAround(here.current)) return;
      nextAct.current = Date.now() + ACT_MS.min + Math.random() * (ACT_MS.max - ACT_MS.min);
      play(pickAction(ACTIONS, new Date()));
    }, 2000);
    return () => clearInterval(timer);
  }, [look.phase, stop, flying, still, p.mood, p.bubble, play, go]);

  useEffect(() => {
    const onResize = () => go(inside(here.current, SIZE, HEIGHT), 0);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [go]);
  useEffect(() => {
    const seen = (e: PointerEvent) => (mouse.current = { x: e.clientX, y: e.clientY });
    window.addEventListener("pointermove", seen, { passive: true });
    return () => window.removeEventListener("pointermove", seen);
  }, []);
  useEffect(() => {
    if (stop) {
      // an inspection runs: not a single movement, also not the rest of a flight
      const r = button.current?.getBoundingClientRect();
      if (r) go({ x: r.x, y: r.y }, 0);
      if (onPicture(here.current)) setAway(true);
      return;
    }
    let last = 0;
    const roam = () => {
      if (dragged.current || document.hidden || Date.now() < last) return;
      if (getLook().phase !== "awake" || acting.current) return; // asleep, waking up, or in an animation
      const from = here.current;
      const inTheWay = !freePlace(from);
      if (!inTheWay) setAway(false);
      const { x, y } = mouse.current;
      const near = Math.hypot(x - from.x - SIZE / 2, y - from.y - HEIGHT / 2) < NEAR;
      if (!inTheWay && (still || near || Date.now() < next.current)) return;
      const found = newPlace(from, inTheWay);
      const to = found?.to ?? (inTheWay && freePlace(inside(home(), SIZE, HEIGHT)) ? home() : null);
      setAway(inTheWay && !to);
      next.current = Date.now() + STAY_MS.min + Math.random() * (STAY_MS.max - STAY_MS.min);
      if (!to || (to.x === from.x && to.y === from.y)) return;
      if (!found?.fly) {
        last = Date.now() + 500;
        setGone(true);
        setTimeout(() => {
          go(to, 0);
          setGone(false);
        }, 220);
        return;
      }
      const ms = Math.round(Math.min(6500, 1300 + Math.hypot(to.x - from.x, to.y - from.y) * (inTheWay ? 1.5 : 6)));
      last = Date.now() + ms;
      go(to, ms);
    };
    const first = setTimeout(roam, 250); // a new page is drawn first
    const timer = setInterval(roam, 1500);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [still, stop, go, p.page]);

  const onPointerDown = useDrag(
    () => here.current,
    (to) => {
      dragged.current = true;
      go(inside(to, SIZE, HEIGHT), 0);
    },
    () => {
      next.current = Date.now() + STAY_MS.max;
      setTimeout(() => (dragged.current = false)); // after the click event of this press
    },
  );
  return (
    <>
      <div
        ref={button}
        className="aichan-roam"
        data-fly={flyMs > 0 || undefined}
        data-gone={gone || undefined}
        style={
          {
            "--lean": `${lean.toFixed(1)}deg`,
            transform: `translate(${at.x}px, ${at.y}px)`,
            visibility: away ? "hidden" : undefined,
            transition: flyMs ? `transform ${flyMs}ms cubic-bezier(.45,.05,.35,1)` : undefined,
          } as CSSProperties
        }
      >
        <button
          type="button"
          className="aichan-press"
          title={p.label}
          aria-label={p.label}
          onPointerDown={onPointerDown}
          onClick={() => !dragged.current && p.onClick()}
        >
          <AiChan
            size={SIZE}
            mood={p.mood}
            eye={eye}
            outfit={look.outfit}
            action={act}
            phase={look.phase === "nap" ? "nap" : null}
          />
        </button>
        {p.talkButton}
      </div>
      {p.bubble && (
        <Paper className="aichan-bubble" data-aichan shadow="xl" radius="lg" withBorder p="sm" style={bubblePlace(at, away)}>
          {p.bubble}
        </Paper>
      )}
    </>
  );
}

const BUBBLE = 340;
// while she has no place on the page: over the menu, so nothing of the page is covered
const OVER_MENU: CSSProperties = { width: 264, left: 8, bottom: 108 };
/** Beside her, on the side with more room; on a page with the live picture over the menu, above her. */
function bubblePlace(at: Point, away: boolean): CSSProperties {
  if (away) return OVER_MENU;
  if (document.querySelector("[data-keep-clear]"))
    return at.x < MENU_W && at.y > 300 ? { ...OVER_MENU, bottom: window.innerHeight - at.y + GAP } : OVER_MENU;
  const right = at.x + SIZE / 2 < window.innerWidth / 2;
  const x = right ? at.x + SIZE + 12 : at.x - BUBBLE - 12;
  const low = at.y + HEIGHT / 2 > window.innerHeight / 2;
  return {
    width: BUBBLE,
    left: Math.max(GAP, Math.min(x, window.innerWidth - BUBBLE - GAP)),
    ...(low ? { bottom: Math.max(GAP, window.innerHeight - at.y - HEIGHT) } : { top: Math.max(GAP, at.y) }),
  };
}

type Drag = (e: ReactPointerEvent<HTMLElement>) => void;

function ChatWindow({ open, live, children }: { open: boolean; live: boolean; children: (drag: Drag) => React.ReactNode }) {
  const fit = useCallback((b: Box): Box => {
    const w = Math.max(live ? MENU_W : 320, Math.min(b.w, window.innerWidth - 2 * GAP));
    const h = Math.max(360, Math.min(b.h, window.innerHeight - 2 * GAP));
    const p = b.x < 0 ? { x: window.innerWidth - w - 24, y: 120 } : b;
    return { ...inside(p, w, h), w, h };
  }, [live]);
  const key = live ? KEY.live : KEY.window; // on the live pages a place of its own: over the menu until somebody moves it
  const [box, setBox] = useState<Box>(() =>
    fit(load(key, live ? { x: GAP, y: window.innerHeight, w: MENU_W, h: 640 } : WINDOW)),
  );
  const now = useRef(box);
  now.current = box;
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onResize = () => setBox((b) => fit(b));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [fit]);
  useEffect(() => {
    if (!open || !el.current) return;
    const seen = new ResizeObserver(() => {
      // the corner of the window was pulled
      const w = el.current?.offsetWidth ?? 0;
      const h = el.current?.offsetHeight ?? 0;
      if (!w || (w === now.current.w && h === now.current.h)) return;
      const b = { ...now.current, w, h };
      setBox(b);
      save(key, b);
    });
    seen.observe(el.current);
    return () => seen.disconnect();
  }, [open, key]);
  const drag = useDrag(
    () => now.current,
    (p) => setBox((b) => ({ ...b, ...inside(p, b.w, b.h) })),
    (moved) => moved && save(key, now.current),
  );
  return (
    <Paper
      ref={el}
      className="aichan-window"
      data-aichan
      hidden={!open}
      shadow="xl"
      radius="lg"
      withBorder
      style={{ left: box.x, top: box.y, width: box.w, height: box.h, minWidth: live ? MENU_W : 320, minHeight: 360 }}
    >
      {children(drag)}
    </Paper>
  );
}
