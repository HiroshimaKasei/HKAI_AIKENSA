import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import ja from "./ja";
import en from "./en";

const saved = localStorage.getItem("aikensa.lang");

void i18n.use(initReactI18next).init({
  resources: { ja: { translation: ja }, en: { translation: en } },
  lng: saved === "en" || saved === "ja" ? saved : "ja", // Japanese is the primary UI language
  fallbackLng: "ja",
  interpolation: { escapeValue: false },
});

export function setLanguage(lng: "ja" | "en") {
  localStorage.setItem("aikensa.lang", lng);
  void i18n.changeLanguage(lng);
  document.documentElement.lang = lng;
}

export default i18n;
