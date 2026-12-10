// How a part is named on screen: the real part number (never a file id such as 828XXW0X0P with X
// placeholders), the short vehicle code (5A45, JC2D …) and the part name.
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { api, type RecipeInfo } from "@/api/client";
import i18n from "@/i18n";
import { sideOf, variantOf } from "@/parts";

type Lang = "ja" | "en";
/** The UI language now (components re-render on a change through their useTranslation()). */
export const uiLang = (): Lang =>
  i18n.language?.startsWith("en") ? "en" : "ja";
type Named = { name: { ja?: string | null; en?: string | null } };

export const partName = (p: Named, lang: Lang) =>
  (lang === "en" ? p.name.en : null) ?? p.name.ja ?? p.name.en ?? "";

export const partNumber = (p: {
  part_number: string;
  display_number?: string | null;
}) => p.display_number || p.part_number;

/** "5A45 · 82832W080P · W/STRIP-RR DOOR,RH" (日常点検 positions: "<prefix> · ① 左カメラ中央"). */
export function partLabel(
  p: RecipeInfo,
  lang: Lang,
  dailyPrefix?: string,
): string {
  if (p.kind === "daily_check")
    return [dailyPrefix, partName(p, lang)].filter(Boolean).join(" · ");
  const num = partNumber(p);
  const name = partName(p, lang);
  // the side (LH / RH) when the name does not say it already ("5A45 · 5902A510 · … (RH)")
  const side = p.side ?? sideOf(variantOf(p.id));
  const said = side && new RegExp(`(^|[^A-Za-z])${side}([^A-Za-z]|$)`).test(name);
  // a part file whose name is only its number (808387UA1A) does not repeat it
  return [
    p.vehicle_code,
    num,
    name !== num && name !== p.part_number ? name : null,
    side && !said ? `(${side})` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Select options for parts, sorted by vehicle, then part number. */
export function partOptions(
  parts: RecipeInfo[],
  dailyPrefix?: string,
  lang: Lang = uiLang(),
) {
  return [...parts]
    .sort(
      (a, b) =>
        Number(a.kind === "daily_check") - Number(b.kind === "daily_check") ||
        (a.vehicle_code ?? "").localeCompare(b.vehicle_code ?? "") ||
        partNumber(a).localeCompare(partNumber(b)),
    )
    .map((p) => ({ value: p.id, label: partLabel(p, lang, dailyPrefix) }));
}

/** Look up a part of the library by recipe id (number + vehicle for screens that only have the id). */
export function usePartInfo(): (
  id: string | null | undefined,
) => RecipeInfo | undefined {
  const parts = useQuery({
    queryKey: ["parts"],
    queryFn: api.parts,
    staleTime: 30000,
  });
  const byId = useMemo(
    () => new Map((parts.data ?? []).map((p) => [p.id, p])),
    [parts.data],
  );
  return (id) => (id ? byId.get(id) : undefined);
}
