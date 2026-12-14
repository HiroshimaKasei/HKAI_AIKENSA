/** The manual's text: one Markdown file per part (worker = 作業者向け, engineer = エンジニア向け) and language.
 * Pictures are in public/manual/<lang>/ (made by scripts/manual.mjs); `img/x.jpg` in the text points there. */
import { type Lang, uiLang } from "@/i18n";
import engineerEn from "./engineer.en.md?raw";
import engineerId from "./engineer.id.md?raw";
import engineerJa from "./engineer.ja.md?raw";
import workerEn from "./worker.en.md?raw";
import workerId from "./worker.id.md?raw";
import workerJa from "./worker.ja.md?raw";

export type ManualDoc = "worker" | "engineer";
export type ManualLang = Lang;

const TEXT: Record<ManualDoc, Record<ManualLang, string>> = {
  worker: { ja: workerJa, en: workerEn, id: workerId },
  engineer: { ja: engineerJa, en: engineerEn, id: engineerId },
};

export const manualText = (doc: ManualDoc, lang: ManualLang) => TEXT[doc][lang];
export const manualImages = (lang: ManualLang) => `/manual/${lang}/`;
/** The PDF made from the print view (scripts/manual.mjs), served from public/manual/. */
export const manualPdf = (doc: ManualDoc, lang: ManualLang) => `/manual/aikensa-manual-${doc}-${lang}.pdf`;
export const asDoc = (v: string | null): ManualDoc => (v === "engineer" ? "engineer" : "worker");
export const asLang = (v: string | null | undefined): ManualLang => uiLang(v ?? "ja");
