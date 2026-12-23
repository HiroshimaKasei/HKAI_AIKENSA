import { useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { AikensaLogo } from "@/components/Brand";
import { asDoc, asLang, manualImages, manualText } from "@/help/content";
import { headings, inline, Markdown } from "@/help/markdown";
import { useStatus } from "@/hooks/useStatus";
import "@/help/manual.css";

declare global {
  interface Window {
    /** set when the page and all its pictures are loaded (scripts/manual.mjs prints it to PDF then) */
    __manualReady?: boolean;
  }
}

/** The manual as white A4 pages: cover, contents, one chapter per page break. Opened from the help page
 * (印刷) and by scripts/manual.mjs, which saves it as public/manual/aikensa-manual-<doc>-<lang>.pdf.
 * `?doc=worker|engineer&lang=ja|en|id` (not under the app layout: no header or menu). */
export function ManualPrintPage() {
  const [params] = useSearchParams();
  const doc = asDoc(params.get("doc"));
  const lang = asLang(params.get("lang"));
  const { t, i18n } = useTranslation();
  const tl = i18n.getFixedT(lang);
  const status = useStatus().data;
  const agc = !!status?.agc;
  const md = manualText(doc, lang, agc);
  // the cover takes the manual's own title (# line); the rest is the text
  const title = /^#\s+(.*)$/m.exec(md)?.[1] ?? tl("help.title");
  const body = md.replace(/^#\s+.*$/m, "");
  const chapters = useMemo(() => headings(body).filter((h) => h.level === 2), [body]);

  useEffect(() => {
    document.title = title.startsWith("AIKENSA") ? title : `AIKENSA ${title}`;
    window.__manualReady = false;
    if (!status) return; // which machine it is: not known yet
    const imgs = Array.from(document.images);
    Promise.all(
      imgs.map((img) =>
        img.complete
          ? Promise.resolve()
          : new Promise<void>((done) => {
              img.addEventListener("load", () => done());
              img.addEventListener("error", () => done());
            }),
      ),
    ).then(() => {
      window.__manualReady = true;
    });
  }, [title, md, !status]); // eslint-disable-line react-hooks/exhaustive-deps

  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="manual-print">
      <div className="manual">
        <section className="cover">
          <AikensaLogo size={44} />
          <h1>{tl("help.title")}</h1>
          <div className="sub">{inline(title)}</div>
          <div className="meta">
            {tl("app.title")} · {today}
          </div>
          <div className="meta">HIROSHIMA KASEI</div>
        </section>
        <section className="print-toc">
          <h2>{tl("help.contents")}</h2>
          <ol>
            {chapters.map((h) => (
              <li key={h.id}>
                <a href={`#${h.id}`}>{h.text.replace(/\*\*|`/g, "")}</a>
              </li>
            ))}
          </ol>
        </section>
        <Markdown
          md={body}
          imageBase={manualImages(lang, agc)}
          labels={{
            note: tl("help.note"),
            tip: tl("help.tip"),
            warning: tl("help.warning"),
            important: tl("help.important"),
            caution: tl("help.warning"),
          }}
        />
      </div>
      {/* t keeps the page re-rendering when the language loads */}
      <span hidden>{t("help.title")}</span>
    </div>
  );
}
