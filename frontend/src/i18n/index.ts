import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import ja from "./ja";
import en from "./en";
import id from "./id";

/** UI languages: Japanese (primary), English, Indonesian (Bahasa Indonesia). */
export type Lang = "ja" | "en" | "id";
export const LANGS: { value: Lang; label: string }[] = [
  { value: "ja", label: "日本語" },
  { value: "en", label: "EN" },
  { value: "id", label: "ID" },
];
const isLang = (v: string | null | undefined): v is Lang => v === "ja" || v === "en" || v === "id";

/** The UI language now (components re-render on a change through their useTranslation()). */
export const uiLang = (v: string | null | undefined = i18n.language): Lang =>
  v?.startsWith("en") ? "en" : v?.startsWith("id") ? "id" : "ja";

/** A text that comes with data (part names, NG reasons, templates: `{ ja, en, id? }`) in a UI language.
 * Indonesian falls back to English (most part files and reasons have only ja / en), English to Japanese. */
export function localText(
  text: Partial<Record<Lang, string | boolean | null>> | null | undefined,
  lang: Lang = uiLang(),
): string | undefined {
  if (!text) return undefined;
  const order: Lang[] = lang === "id" ? ["id", "en", "ja"] : lang === "en" ? ["en", "ja"] : ["ja", "en"];
  for (const l of order) {
    const v = text[l];
    if (typeof v === "string" && v) return v;
  }
  return undefined;
}

const saved = localStorage.getItem("aikensa.lang");

void i18n.use(initReactI18next).init({
  resources: { ja: { translation: ja }, en: { translation: en }, id: { translation: id } },
  lng: isLang(saved) ? saved : "ja", // Japanese is the primary UI language
  fallbackLng: { id: ["en", "ja"], default: ["ja"] },
  interpolation: { escapeValue: false },
});
document.documentElement.lang = i18n.language;

export function setLanguage(lng: Lang) {
  localStorage.setItem("aikensa.lang", lng);
  void i18n.changeLanguage(lng);
  document.documentElement.lang = lng;
}

export default i18n;
