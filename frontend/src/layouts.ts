// Inspection layouts (検査レイアウト, made in the 検査ビルダー): several parts inspected with one press.
// A selection is a recipe id or "layout:<id>".
import { useQuery } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import { api, type LayoutRow } from "@/api/client";
import { type Lang, localText } from "@/i18n";

export const layoutKey = (id: string) => `layout:${id}`;
export const isLayout = (selection: string | null | undefined) => !!selection?.startsWith("layout:");

export const layoutName = (l: { id: string; name: Parameters<typeof localText>[0] }, lang: Lang) =>
  localText(l.name, lang) ?? l.id;

/** "P1", or the position's own name. */
export const positionLabel = (p: { label?: string | null }, no: number) => p.label?.trim() || `P${no}`;

export function useLayouts() {
  return useQuery({ queryKey: ["layouts"], queryFn: api.layouts, staleTime: 30_000 });
}

/** Select options of the layouts, to put behind the parts. */
export const layoutOptions = (rows: LayoutRow[] | undefined, t: TFunction, lang: Lang) =>
  (rows ?? []).map((r) => ({
    value: layoutKey(r.layout.id),
    label: `${t("layout.one")} · ${layoutName(r.layout, lang)}`,
  }));

export const STATE_COLOR: Record<string, string> = {
  OK: "green",
  NG: "red",
  RECHECK: "orange",
  EMPTY: "gray",
  OFF: "gray",
};

/** One colour per position (P1 …), the same on the canvas and in the list. */
const POSITION_COLORS = ["#228be6", "#fd7e14", "#40c057", "#be4bdb", "#fab005", "#15aabf", "#f06595", "#94d82d"];
export const positionColor = (i: number) => POSITION_COLORS[i % POSITION_COLORS.length]!;

export * from "@/layoutGeometry";
