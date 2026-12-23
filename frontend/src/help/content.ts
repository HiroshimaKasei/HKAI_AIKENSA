/** The manual's text: one Markdown file per part (worker = 作業者向け, engineer = エンジニア向け) and language.
 * Pictures are in public/manual/<lang>/ (made by scripts/manual.mjs); `img/x.jpg` in the text points there.
 * The AGC machine (branch agc) has its own worker manual (worker.agc.*.md), its parts of the engineer manual
 * (machine.ts) and its own pictures (public/manual/agc/<lang>/) and PDFs. */
import { type Lang, uiLang } from "@/i18n";
import engineerEn from "./engineer.en.md?raw";
import engineerId from "./engineer.id.md?raw";
import engineerJa from "./engineer.ja.md?raw";
import { forMachine } from "./machine";
import agcWorkerEn from "./worker.agc.en.md?raw";
import agcWorkerId from "./worker.agc.id.md?raw";
import agcWorkerJa from "./worker.agc.ja.md?raw";
import workerEn from "./worker.en.md?raw";
import workerId from "./worker.id.md?raw";
import workerJa from "./worker.ja.md?raw";

export type ManualDoc = "worker" | "engineer";
export type ManualLang = Lang;

const TEXT: Record<ManualDoc, Record<ManualLang, string>> = {
  worker: { ja: workerJa, en: workerEn, id: workerId },
  engineer: { ja: engineerJa, en: engineerEn, id: engineerId },
};

const AGC_WORKER: Record<ManualLang, string> = { ja: agcWorkerJa, en: agcWorkerEn, id: agcWorkerId };

export const manualText = (doc: ManualDoc, lang: ManualLang, agc: boolean) =>
  forMachine(agc && doc === "worker" ? AGC_WORKER[lang] : TEXT[doc][lang], agc);
export const manualImages = (lang: ManualLang, agc: boolean) => `/manual/${agc ? "agc/" : ""}${lang}/`;
/** The PDF made from the print view (scripts/manual.mjs), served from public/manual/. */
export const manualPdf = (doc: ManualDoc, lang: ManualLang, agc: boolean) =>
  `/manual/${agc ? "agc/aikensa-agc" : "aikensa"}-manual-${doc}-${lang}.pdf`;
export const asDoc = (v: string | null): ManualDoc => (v === "engineer" ? "engineer" : "worker");
export const asLang = (v: string | null | undefined): ManualLang => uiLang(v ?? "ja");
