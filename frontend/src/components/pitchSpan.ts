// What a pitch column measures, from the API's `spans` ((from, to) per column): L / R = rubber end,
// C<k> = clip k (1 = leftmost), an appended step id (e.g. katabu), <table>@C<k> (a per-clip value such as
// the clip height) or TOTAL.
import type { TFunction } from "i18next";

export function spanText(t: TFunction, span: [string, string] | readonly string[] | undefined): string {
  if (!span) return "";
  const [from, to] = span as [string, string];
  const name = (x: string) => (x === "L" ? t("parts.spanLeft") : x === "R" ? t("parts.spanRight") : x);
  if (from === "TOTAL") return t("parts.spanTotal");
  const at = from.indexOf("@");
  if (at > 0) return `${t(`parts.spanStep.${from.slice(0, at)}`, { defaultValue: from.slice(0, at) })} ${from.slice(at + 1)}`;
  if (!to) return t(`parts.spanStep.${from}`, { defaultValue: from });
  return `${name(from)}→${name(to)}`;
}
