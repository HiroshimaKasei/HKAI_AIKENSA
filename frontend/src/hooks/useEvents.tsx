// One shared /ws/events connection for the whole app, with automatic reconnect.
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { wsUrl, type AikensaEvent } from "@/api/client";

type WsState = "connecting" | "open" | "closed";

interface EventsCtx {
  state: WsState;
  events: AikensaEvent[]; // newest first
}

const Ctx = createContext<EventsCtx>({ state: "connecting", events: [] });
const MAX_EVENTS = 200;

// Events that change what /api/status returns -> refresh it immediately instead of waiting for polling.
const STATUS_EVENTS = new Set(["camera.state", "io.connection", "io.input", "io.outputs", "inspection.trigger"]);

export function EventsProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<WsState>("connecting");
  const [events, setEvents] = useState<AikensaEvent[]>([]);
  const qc = useQueryClient();
  const retry = useRef(0);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let disposed = false;

    const connect = () => {
      setState("connecting");
      ws = new WebSocket(wsUrl("/ws/events"));
      ws.onopen = () => {
        retry.current = 0;
        setState("open");
        void qc.invalidateQueries();
      };
      ws.onmessage = (msg) => {
        const ev = JSON.parse(msg.data as string) as { type: string; ts?: number; data?: Record<string, unknown> };
        if (ev.type === "ping") return;
        if (ev.type === "hello") {
          const recent = (ev.data?.recent ?? []) as AikensaEvent[];
          setEvents([...recent].reverse());
          return;
        }
        setEvents((prev) => [ev as AikensaEvent, ...prev].slice(0, MAX_EVENTS));
        if (STATUS_EVENTS.has(ev.type)) void qc.invalidateQueries({ queryKey: ["status"] });
        if (ev.type === "models.updates") void qc.invalidateQueries({ queryKey: ["modelUpdates"] });
        if (ev.type === "layouts.changed") void qc.invalidateQueries({ queryKey: ["layouts"] });
        if (ev.type === "parts.updates") void qc.invalidateQueries({ queryKey: ["partUpdates"] });
        if (ev.type.startsWith("production.") || ev.type === "inspection.result") {
          void qc.invalidateQueries({ queryKey: ["production"] });
          if (ev.type === "inspection.result") void qc.invalidateQueries({ queryKey: ["results"] });
        }
      };
      ws.onclose = () => {
        if (disposed) return;
        setState("closed");
        const delay = Math.min(500 * 2 ** retry.current, 10_000);
        retry.current += 1;
        timer = window.setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, [qc]);

  return <Ctx.Provider value={{ state, events }}>{children}</Ctx.Provider>;
}

export const useEvents = () => useContext(Ctx);
