// Helpers for part / variant ids shared by the operator and engineering screens.

export type Side = "LH" | "RH";

/** LH and RH always have their own colours (neither is green / red: those mean OK / NG). */
export const SIDE_COLOR: Record<Side, string> = { LH: "cyan", RH: "orange" };

/** The variant of a recipe id ("828387YA6A/RH" -> "RH"), or null. */
export function variantOf(recipeId: string): string | null {
  const i = recipeId.indexOf("/");
  return i < 0 ? null : recipeId.slice(i + 1);
}

/** Which side a variant name stands for: "RH", "LH", or names ending in them ("KATABU_NASHI_RH"). */
export function sideOf(variant: string | null | undefined): Side | null {
  const m = /(?:^|[_\-. ])(RH|LH)$/i.exec(variant ?? "");
  return m ? (m[1]!.toUpperCase() as Side) : null;
}

/** Badge colour of a variant: its side colour, else the default. */
export function variantColor(variant: string | null | undefined): string | undefined {
  const s = sideOf(variant);
  return s ? SIDE_COLOR[s] : undefined;
}
