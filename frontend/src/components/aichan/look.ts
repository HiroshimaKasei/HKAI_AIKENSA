// What あい-ちゃん wears and whether she sleeps: one state for the whole window, so that she keeps her outfit and
// stays awake when her chat window opens and closes (the one on the page is drawn anew then).
import { useSyncExternalStore } from "react";

import { fitsDay, pickOutfit } from "./calendar";
import { OUTFITS, type Outfit } from "./outfits";

/** nap: she sleeps on the left (at the start, and after a long time without anybody at the PC); wake: she wakes up */
export type Phase = "nap" | "wake" | "awake";
export interface Look {
  outfit: Outfit;
  phase: Phase;
  changedAt: number;
  /** put on from 設定 → アシスタント: kept until she sleeps again */
  chosen: boolean;
  /** she was awake once in this window: a sleep from now on lasts until somebody comes */
  woke: boolean;
}

const CHANGE_MS = 2 * 60 * 60 * 1000; // a new outfit every two hours

let look: Look = { outfit: pickOutfit(OUTFITS, new Date()), phase: "nap", changedAt: Date.now(), chosen: false, woke: false };
const subs = new Set<() => void>();

export function setLook(change: Partial<Look>) {
  look = { ...look, ...change };
  for (const f of subs) f();
}
export const getLook = () => look;
export function useLook(): Look {
  return useSyncExternalStore(
    (cb) => {
      subs.add(cb);
      return () => subs.delete(cb);
    },
    () => look,
  );
}

/** Another outfit: ``chosen`` = this one (from the settings page), else one for today by chance. */
export function changeOutfit(chosen?: Outfit) {
  const outfit = chosen ?? pickOutfit(OUTFITS, new Date(), Math.random, look.outfit.id);
  setLook({ outfit, changedAt: Date.now(), chosen: !!chosen });
}

/** Time for another outfit: two hours are over, or the day changed (Christmas began or ended …). */
export function outfitDue(now = new Date()): boolean {
  return !look.chosen && (!fitsDay(look.outfit, now) || now.getTime() - look.changedAt > CHANGE_MS);
}

export const outfitById = (id: string) => OUTFITS.find((o) => o.id === id);
