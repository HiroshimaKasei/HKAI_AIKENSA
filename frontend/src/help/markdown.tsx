/**
 * A small Markdown renderer for the manual (frontend/src/help/*.md): headings with ids (`## Title {#id}`),
 * paragraphs, lists (one nesting level), tables, figures (`![caption](img/x.jpg)`), callouts
 * (`> [!NOTE]`, `[!TIP]`, `[!WARNING]`, `[!IMPORTANT]`) and inline **bold**, `code`, [links](/path).
 * Only what the manual uses: no HTML pass-through.
 */
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export type Heading = { level: number; id: string; text: string };

type Block =
  | { k: "h"; level: number; id: string; text: string }
  | { k: "p"; text: string }
  | { k: "hr" }
  | { k: "code"; text: string }
  | { k: "fig"; src: string; caption: string; small: boolean }
  | { k: "list"; ordered: boolean; items: { text: string; sub: string[]; subOrdered: boolean }[] }
  | { k: "table"; head: string[]; rows: string[][] }
  | { k: "call"; kind: string; title: string; body: Block[] };

const slug = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-|-$/g, "");

function parseHeading(line: string): Block | null {
  const m = /^(#{1,4})\s+(.*?)(?:\s*\{#([\w-]+)\})?\s*$/.exec(line);
  if (!m) return null;
  const text = m[2] ?? "";
  return { k: "h", level: (m[1] ?? "").length, text, id: m[3] ?? slug(text) };
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((c) => c.trim());

export function parse(md: string): Block[] {
  const lines = md.replace(/\r\n/g, "\n").split("\n");
  const at = (j: number): string => lines[j] ?? "";
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = at(i);
    if (!line.trim()) {
      i++;
      continue;
    }
    const h = parseHeading(line);
    if (h) {
      out.push(h);
      i++;
      continue;
    }
    if (line.trim().startsWith("```")) {
      // fenced code (e.g. a recipe block to copy): kept as written
      const body: string[] = [];
      i++;
      while (i < lines.length && !at(i).trim().startsWith("```")) body.push(at(i++));
      i++;
      out.push({ k: "code", text: body.join("\n") });
      continue;
    }
    if (/^-{3,}\s*$/.test(line)) {
      out.push({ k: "hr" });
      i++;
      continue;
    }
    const fig = /^!\[(.*?)\]\((\S+?)(?:\s+"(small)")?\)\s*$/.exec(line);
    if (fig) {
      out.push({ k: "fig", caption: fig[1] ?? "", src: fig[2] ?? "", small: !!fig[3] });
      i++;
      continue;
    }
    if (line.startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && at(i).startsWith(">")) body.push(at(i++).replace(/^>\s?/, ""));
      const m = /^\[!(\w+)\]\s*(.*)$/.exec(body[0] ?? "");
      out.push({
        k: "call",
        kind: m ? (m[1] ?? "note").toLowerCase() : "note",
        title: m ? (m[2] ?? "") : "",
        body: parse((m ? body.slice(1) : body).join("\n")),
      });
      continue;
    }
    if (line.trim().startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && at(i).trim().startsWith("|")) {
        if (!/^\s*\|[\s:|-]+\|\s*$/.test(at(i))) rows.push(cells(at(i)));
        i++;
      }
      out.push({ k: "table", head: rows[0] ?? [], rows: rows.slice(1) });
      continue;
    }
    const item = /^(\d+\.|[-*])\s+(.*)$/.exec(line);
    if (item) {
      const ordered = item[1] !== "-" && item[1] !== "*";
      const items: { text: string; sub: string[]; subOrdered: boolean }[] = [];
      while (i < lines.length) {
        const l = at(i);
        const top = /^(\d+\.|[-*])\s+(.*)$/.exec(l);
        const sub = /^\s{2,}(\d+\.|[-*])\s+(.*)$/.exec(l);
        if (top) {
          items.push({ text: top[2] ?? "", sub: [], subOrdered: false });
        } else if (sub && items.length) {
          const last = items[items.length - 1]!;
          last.sub.push(sub[2] ?? "");
          last.subOrdered = sub[1] !== "-" && sub[1] !== "*";
        } else if (/^\s{2,}\S/.test(l) && items.length) {
          const last = items[items.length - 1]!;
          if (last.sub.length) last.sub[last.sub.length - 1] += " " + l.trim();
          else last.text += " " + l.trim();
        } else break;
        i++;
      }
      out.push({ k: "list", ordered, items });
      continue;
    }
    const para: string[] = [];
    while (
      i < lines.length &&
      at(i).trim() &&
      !parseHeading(at(i)) &&
      !/^(>|\||!\[|```|(\d+\.|[-*])\s|-{3,}\s*$)/.test(at(i).trim())
    )
      para.push(at(i++).trim());
    if (para.length) out.push({ k: "p", text: para.join(" ") });
    else i++; // a line no rule takes (never loop forever)
  }
  return out;
}

export function headings(md: string): Heading[] {
  return parse(md).flatMap((b) => (b.k === "h" ? [{ level: b.level, id: b.id, text: b.text }] : []));
}

/** Inline: **bold**, `code`, [text](href) (app paths become router links), line break `\\`. */
export function inline(text: string, key = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0;
  let n = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const k = `${key}-${n++}`;
    if (m[1] !== undefined) out.push(<strong key={k}>{inline(m[1], k)}</strong>);
    else if (m[2] !== undefined) out.push(<code key={k}>{m[2]}</code>);
    else {
      const href = m[4] ?? "";
      out.push(
        href.startsWith("/") ? (
          <Link key={k} to={href}>
            {inline(m[3] ?? "", k)}
          </Link>
        ) : href.startsWith("#") ? (
          <a key={k} href={href}>
            {inline(m[3] ?? "", k)}
          </a>
        ) : (
          <a key={k} href={href} target="_blank" rel="noreferrer">
            {inline(m[3] ?? "", k)}
          </a>
        ),
      );
    }
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const CALLOUT_ICON: Record<string, string> = { note: "ℹ", tip: "✓", warning: "⚠", important: "!", caution: "⚠" };

export function Markdown({
  md,
  imageBase,
  onImage,
  labels,
}: {
  md: string;
  /** where `img/x.jpg` points to, e.g. /manual/ja/ */
  imageBase: string;
  onImage?: (src: string, caption: string) => void;
  /** callout titles when the source gives none */
  labels: Record<string, string>;
}) {
  const render = (blocks: Block[], key: string): ReactNode[] =>
    blocks.map((b, i) => {
      const k = `${key}.${i}`;
      switch (b.k) {
        case "h": {
          const H = `h${b.level}` as "h1";
          return (
            <H key={k} id={b.id}>
              {inline(b.text, k)}
            </H>
          );
        }
        case "p":
          return <p key={k}>{inline(b.text, k)}</p>;
        case "hr":
          return <hr key={k} />;
        case "code":
          return (
            <pre key={k} className="code">
              <code>{b.text}</code>
            </pre>
          );
        case "fig": {
          const src = b.src.startsWith("img/") ? imageBase + b.src.slice(4) : b.src;
          return (
            <figure key={k} className={b.small ? "small" : undefined}>
              <img
                src={src}
                alt={b.caption}
                loading="eager"
                onClick={onImage ? () => onImage(src, b.caption) : undefined}
                style={onImage ? { cursor: "zoom-in" } : undefined}
              />
              {b.caption && <figcaption>{inline(b.caption, k)}</figcaption>}
            </figure>
          );
        }
        case "list": {
          const L = b.ordered ? "ol" : "ul";
          return (
            <L key={k}>
              {b.items.map((it, j) => {
                const SubL = it.subOrdered ? "ol" : "ul";
                return (
                  <li key={j}>
                    {inline(it.text, `${k}.${j}`)}
                    {it.sub.length > 0 && (
                      <SubL>
                        {it.sub.map((s, x) => (
                          <li key={x}>{inline(s, `${k}.${j}.${x}`)}</li>
                        ))}
                      </SubL>
                    )}
                  </li>
                );
              })}
            </L>
          );
        }
        case "table":
          return (
            <div key={k} className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {b.head.map((c, j) => (
                      <th key={j}>{inline(c, `${k}.h${j}`)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.rows.map((r, j) => (
                    <tr key={j}>
                      {r.map((c, x) => (
                        <td key={x}>{inline(c, `${k}.${j}.${x}`)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        case "call":
          return (
            <aside key={k} className={`callout ${b.kind}`}>
              <div className="callout-title">
                <span className="callout-icon">{CALLOUT_ICON[b.kind] ?? "ℹ"}</span>
                {inline(b.title || labels[b.kind] || "", k)}
              </div>
              {render(b.body, k)}
            </aside>
          );
      }
    });
  return <>{render(parse(md), "m")}</>;
}
