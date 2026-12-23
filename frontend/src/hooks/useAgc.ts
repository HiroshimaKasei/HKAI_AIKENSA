import { useStatus } from "@/hooks/useStatus";

/** Is this PC an AGC machine (branch agc)? false too while the status is not here yet: a page whose content differs
 * waits for it (``ForStation`` in main.tsx). */
export function useAgc(): boolean {
  return !!useStatus().data?.agc;
}
