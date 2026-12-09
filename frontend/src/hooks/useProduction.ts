import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, soundUrl, type AikensaEvent } from "@/api/client";
import { useEvents } from "@/hooks/useEvents";

/** Production state (part, operator, counters, last result); refreshed by production events. */
export function useProduction() {
  return useQuery({ queryKey: ["production"], queryFn: api.production, refetchInterval: 5000 });
}

/** Production metrics of one day (default today): counts, 稼働時間, 出来高 … Under the "production" key, so
 * every refresh of the production state after an inspection refreshes it too. */
export function useProductionSummary(day?: string) {
  return useQuery({
    queryKey: ["production", "summary", day ?? "today"],
    queryFn: () => api.productionSummary(day),
    refetchInterval: 30000,
  });
}

/** Play a file of the sound library (config/sounds). Browsers may block sound until the page was clicked once. */
export function playSound(name: string | null | undefined) {
  if (!name) return;
  const a = new Audio(soundUrl(name));
  void a.play().catch(() => undefined);
}

/** Calls ``handler`` once for every new event (not for the history replayed when the page connects). */
export function useNewEvents(handler: (ev: AikensaEvent) => void) {
  const { events } = useEvents();
  const since = useRef(Date.now() / 1000);
  const seen = useRef(new WeakSet<AikensaEvent>());
  const fn = useRef(handler);
  fn.current = handler;
  useEffect(() => {
    // events are newest first; handle the unseen ones oldest first
    const fresh = events.filter((e) => e.ts >= since.current && !seen.current.has(e));
    for (const e of fresh.reverse()) {
      seen.current.add(e);
      fn.current(e);
    }
  }, [events]);
}
