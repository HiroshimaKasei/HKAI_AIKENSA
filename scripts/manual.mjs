// Pictures and PDFs of the user manual (frontend/src/help/*.md), made with headless Chrome / Edge (no packages:
// Node's own WebSocket talks the DevTools protocol).
//
//   node scripts/manual.mjs --base http://127.0.0.1:8015 [--lang ja|en|id] [--only name1,name2] [--no-shots] [--no-pdf]
//
// --base is a running AIKENSA, best a scratch one (AIKENSA_HOME = a copy, simulated cameras): the shots click
// through its screens (they never press 検査 on real hardware: use a simulated station). Pictures go to
// frontend/public/manual/<lang>/<name>.jpg (shot list: scripts/manual-shots.mjs), the README's to docs/pictures/, the PDFs to
// frontend/public/manual/aikensa-manual-<worker|engineer>-<lang>.pdf, printed from /manual-print, so build the UI
// first (npm run build) and make sure the server serves that build.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { SHOTS } from "./manual-shots.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = join(ROOT, "frontend", "public", "manual");
const README_OUT = join(ROOT, "docs", "pictures"); // the same pages without marks, for README.md / README.en.md
const WIDTH = 1680; // the shape of a station's screen (1920 x 1080), a bit smaller: the text stays readable on paper
const HEIGHT = 945;

const args = Object.fromEntries(
  process.argv.slice(2).map((a, i, all) => (a.startsWith("--") ? [a.slice(2), all[i + 1]?.startsWith("--") ? true : (all[i + 1] ?? true)] : [])).filter((x) => x.length),
);
const BASE = String(args.base ?? "http://127.0.0.1:8015").replace(/\/$/, "");
// --mask "<from>=<to>[;<from>=<to>...]": replace texts shown on the pages (a scratch data folder, its port) before
// each shot
const MASKS = typeof args.mask === "string" ? args.mask.split(";").map((m) => m.split("=")) : [];
const LANGS = args.lang ? [String(args.lang)] : ["ja", "en", "id"];
const ONLY = args.only ? new Set(String(args.only).split(",")) : null;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findBrowser() {
  const c = [
    process.env.CHROME_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  ].filter(Boolean);
  const hit = c.find((p) => existsSync(p));
  if (!hit) throw new Error("no Chrome / Edge found (set CHROME_PATH)");
  return hit;
}

async function launch() {
  const port = 9300 + Math.floor(Math.random() * 400);
  const profile = mkdtempSync(join(tmpdir(), "aikensa-manual-"));
  const proc = spawn(
    findBrowser(),
    [
      "--headless=new",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      `--window-size=${WIDTH},${HEIGHT}`,
      "--hide-scrollbars",
      "--no-first-run",
      "--no-default-browser-check",
      "--force-device-scale-factor=1",
      "--mute-audio", // あい-ちゃん talks in one shot
      "--autoplay-policy=no-user-gesture-required",
      "about:blank",
    ],
    { stdio: "ignore" },
  );
  let targets = null;
  for (let i = 0; i < 50 && !targets; i++) {
    await sleep(200);
    try {
      targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    } catch {
      /* not up yet */
    }
  }
  const page = targets?.find((t) => t.type === "page");
  if (!page) throw new Error("the browser did not start");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => {
    ws.onopen = r;
    ws.onerror = j;
  });
  let id = 0;
  const pending = new Map();
  const listeners = new Set();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { ok, fail } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? fail(new Error(`${msg.error.message} ${msg.error.data ?? ""}`)) : ok(msg.result);
    } else if (msg.method) for (const l of listeners) l(msg);
  };
  // a browser that gives no answer any more must not stop the run: see `noAnswer` below
  const send = (method, params = {}, s = 60) =>
    new Promise((ok, fail) => {
      const n = ++id;
      const late = setTimeout(() => {
        pending.delete(n);
        fail(Object.assign(new Error(`no answer from the browser to ${method} within ${s} s`), { noAnswer: true }));
      }, s * 1000);
      const done = (f) => (v) => {
        clearTimeout(late);
        f(v);
      };
      pending.set(n, { ok: done(ok), fail: done(fail) });
      ws.send(JSON.stringify({ id: n, method, params }));
    });
  // ends the browser with all its processes, then its temporary folder
  const close = async () => {
    const ended = new Promise((r) => (proc.exitCode !== null ? r() : proc.once("exit", r)));
    send("Browser.close", {}, 5).catch(() => {});
    await Promise.race([ended, sleep(8000)]);
    if (proc.exitCode === null) proc.kill();
    ws.close();
    try {
      rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
    } catch (e) {
      console.warn(`  ! the browser's temporary folder is still in use: ${e.path ?? profile}`);
    }
  };
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: WIDTH, height: HEIGHT, deviceScaleFactor: 1, mobile: false });
  return { send, close, listeners };
}

/** Run JS in the page; returns its value (promises awaited). */
async function js(b, expr) {
  const r = await b.send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }, 90);
  if (r.exceptionDetails) throw new Error(`page: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
  return r.result.value;
}

async function navigate(b, url) {
  await b.send("Page.navigate", { url });
  for (let i = 0; i < 100; i++) {
    await sleep(100);
    if ((await js(b, "document.readyState")) === "complete") break;
  }
}

// --- helpers that run inside the page ------------------------------------------------------------------------
// find(spec): an element by CSS selector ({css}) or by its visible text ({text}: the smallest visible element whose
// own text is or starts with it; {within} narrows to a container's text).
const PAGE_HELPERS = String.raw`
window.__man = {
  visible(el) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== "hidden" && st.display !== "none";
  },
  find(spec) {
    if (spec.css) {
      const all = [...document.querySelectorAll(spec.css)].filter((e) => this.visible(e));
      return all[spec.nth ?? 0] ?? null;
    }
    const want = spec.text.trim().toLowerCase();
    let scope = document.body;
    if (spec.within) scope = this.find(spec.within) ?? document.body;
    const all = [...scope.querySelectorAll("*")].filter((e) => this.visible(e));
    const norm = (s) => (s ?? "").replace(/\s+/g, " ").trim().toLowerCase();
    let hits = all.filter((e) => norm(e.innerText) === want);
    if (!hits.length) hits = all.filter((e) => norm(e.innerText).startsWith(want));
    if (!hits.length) hits = all.filter((e) => (e.getAttribute("placeholder") ?? e.getAttribute("aria-label") ?? "").toLowerCase() === want);
    if (!hits.length && spec.contains) hits = all.filter((e) => norm(e.innerText).includes(want));
    // the innermost hit, then climb to a clickable / framed parent when asked
    hits = hits.filter((e) => !hits.some((o) => o !== e && e.contains(o)));
    let el = hits[spec.nth ?? 0] ?? null;
    if (el && spec.up) for (let i = 0; i < spec.up && el.parentElement; i++) el = el.parentElement;
    if (el && spec.closest) el = el.closest(spec.closest) ?? el;
    return el;
  },
  rect(spec) {
    const el = this.find(spec);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: r.left, y: r.top, w: r.width, h: r.height, sx: window.scrollX, sy: window.scrollY };
  },
  click(spec) {
    const el = this.find(spec);
    if (!el) return false;
    el.scrollIntoView({ block: "center" });
    (el.closest("button,a,[role=button],[role=tab],[role=option],label,input") ?? el).click();
    return true;
  },
  mark(marks) {
    document.querySelectorAll(".__man-mark").forEach((e) => e.remove());
    const missing = [];
    for (const m of marks) {
      const el = this.find(m);
      if (!el) { missing.push(m.text ?? m.css); continue; }
      const r = el.getBoundingClientRect();
      const pad = m.pad ?? 4;
      const box = document.createElement("div");
      box.className = "__man-mark";
      Object.assign(box.style, {
        position: "fixed", left: (r.left - pad) + "px", top: (r.top - pad) + "px",
        width: (r.width + 2 * pad) + "px", height: (r.height + 2 * pad) + "px",
        border: "3px solid #ff2d55", borderRadius: "8px", zIndex: 2147483646, pointerEvents: "none",
        boxShadow: "0 0 0 2px rgba(255,255,255,0.85), 0 0 14px rgba(255,45,85,0.6)",
      });
      document.body.appendChild(box);
      if (m.n !== undefined) {
        const b = document.createElement("div");
        b.className = "__man-mark";
        b.textContent = String(m.n);
        const size = 30;
        const pos = m.at ?? "tl";
        let x = r.left - pad - size / 2, y = r.top - pad - size / 2;
        if (pos.includes("r")) x = r.right + pad - size / 2;
        if (pos.includes("b")) y = r.bottom + pad - size / 2;
        if (pos === "l") { x = r.left - pad - size - 6; y = r.top + r.height / 2 - size / 2; }
        if (pos === "r") { x = r.right + pad + 6; y = r.top + r.height / 2 - size / 2; }
        x = Math.max(2, Math.min(innerWidth - size - 2, x));
        y = Math.max(2, Math.min(innerHeight - size - 2, y));
        Object.assign(b.style, {
          position: "fixed", left: x + "px", top: y + "px", width: size + "px", height: size + "px",
          borderRadius: "50%", background: "#ff2d55", color: "#fff", font: "700 17px 'Segoe UI', sans-serif",
          display: "flex", alignItems: "center", justifyContent: "center", zIndex: 2147483647,
          border: "2px solid #fff", boxShadow: "0 2px 6px rgba(0,0,0,0.5)", pointerEvents: "none",
        });
        document.body.appendChild(b);
      }
    }
    return missing;
  },
  async waitText(spec, ms) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      if (this.find(spec)) return true;
      await new Promise((r) => setTimeout(r, 150));
    }
    return false;
  },
};
`;

// Indonesian (id): the shot list gives ja / en texts; the id text is looked up in the UI translations (the en.ts
// string whose key has that text in id.ts; Node strips the types), or given as a third value T(ja, en, id) where a
// text is not one UI string. Texts joined from UI strings ("Server: Connected") are looked up piece by piece.
const loadUi = async (f) => (await import(pathToFileURL(join(ROOT, "frontend", "src", "i18n", f)).href)).default;
const flat = (o, p = "", out = {}) => {
  for (const [k, v] of Object.entries(o)) typeof v === "string" ? (out[p + k] = v) : flat(v, `${p}${k}.`, out);
  return out;
};
const EN_ID = new Map();
if (LANGS.includes("id")) {
  const [en, id] = [flat(await loadUi("en.ts")), flat(await loadUi("id.ts"))];
  for (const [k, v] of Object.entries(en)) if (id[k] && !EN_ID.has(v.toLowerCase())) EN_ID.set(v.toLowerCase(), id[k]);
}
const toId = (en) => {
  if (typeof en !== "string") return en;
  const one = (s) => EN_ID.get(s.trim().toLowerCase());
  if (one(en)) return one(en);
  const parts = en.split(/( — | · | → |: )/);
  const any = parts.some((p, i) => i % 2 === 0 && one(p));
  return any ? parts.map((p, i) => (i % 2 === 0 ? (one(p) ?? p) : p)).join("") : en;
};
const isT = (v) => v && typeof v === "object" && !Array.isArray(v) && (v.ja !== undefined || v.en !== undefined);
const textIn = (v, lang) => (lang === "id" ? (v.id ?? toId(v.en)) : v[lang]);
const pick = (v, lang) => (isT(v) ? textIn(v, lang) : v);
/** a spec with {ja, en, id?} text alternatives resolved for the language */
function spec(s, lang) {
  if (typeof s === "string") return { text: s };
  if (isT(s)) return { text: textIn(s, lang) };
  const out = { ...s };
  if (s.text !== undefined) out.text = pick(s.text, lang);
  if (s.within) out.within = spec(s.within, lang);
  return out;
}

/** Asks the server until its answer contains all the texts in `has` (e.g. the AI assistant is ready). */
async function poll({ path, has, s = 120 }) {
  for (const end = Date.now() + s * 1000; Date.now() < end; await sleep(1000)) {
    const text = await (await fetch(BASE + path)).text();
    if (has.every((h) => text.includes(h))) return;
  }
  throw new Error(`${path} never had ${has.join(" ")}`);
}

/** One picture. What `after` undoes on the server (a password, a switch) is undone also when the picture failed. */
async function shoot(b, shot, lang) {
  try {
    await take(b, shot, lang);
  } finally {
    for (const { api } of shot.after ?? [])
      if (api) await fetch(BASE + api.path, { method: api.method ?? "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(api.body ?? {}) });
  }
}

async function take(b, shot, lang) {
  const [width, height] = shot.size ?? [WIDTH, HEIGHT];
  await b.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  for (const step of shot.before ?? []) {
    if (step.poll) await poll(step.poll);
    if (step.api) await fetch(BASE + step.api.path, { method: step.api.method ?? "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(step.api.body ?? {}) });
  }
  await navigate(b, BASE + shot.url);
  await js(b, PAGE_HELPERS);
  await sleep(shot.settle ?? 1500);
  if (shot.skipWithout && !(await js(b, `Boolean(document.querySelector(${JSON.stringify(shot.skipWithout)}))`))) {
    console.warn(`  ! ${shot.name} (${lang}): kept the old picture (nothing matches ${shot.skipWithout} now)`);
    return;
  }
  for (const step of shot.steps ?? []) {
    await js(b, PAGE_HELPERS);
    if (step.click) {
      const s = spec(step.click, lang);
      await js(b, `window.__man.waitText(${JSON.stringify(s)}, 6000)`);
      const ok = await js(b, `window.__man.click(${JSON.stringify(s)})`);
      if (!ok) throw new Error(`${shot.name}: nothing to click for ${JSON.stringify(s)}`);
    }
    if (step.type) {
      await b.send("Input.insertText", { text: String(pick(step.type, lang)) });
    }
    if (step.key) {
      for (const type of ["keyDown", "keyUp"])
        await b.send("Input.dispatchKeyEvent", { type, key: step.key, code: step.key, windowsVirtualKeyCode: step.key === "Enter" ? 13 : step.key === "ArrowDown" ? 40 : step.key === "Escape" ? 27 : 0 });
    }
    if (step.js) await js(b, pick(step.js, lang));
    if (step.api) await fetch(BASE + step.api.path, { method: step.api.method ?? "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(step.api.body ?? {}) });
    if (step.scroll) {
      const s = spec(step.scroll, lang);
      await js(b, `window.__man.find(${JSON.stringify(s)})?.scrollIntoView({block: ${JSON.stringify(step.block ?? "start")}})`);
      if (step.by) await js(b, `window.scrollBy(0, ${step.by})`);
    }
    if (step.wait) {
      const s = spec(step.wait, lang);
      if (!(await js(b, `window.__man.waitText(${JSON.stringify(s)}, ${step.ms ?? 8000})`))) throw new Error(`${shot.name}: never saw ${JSON.stringify(s)}`);
    }
    await sleep(step.sleep ?? 500);
  }
  await js(b, PAGE_HELPERS);
  for (const mask of MASKS) await js(b, `(() => {
    const [from, to] = ${JSON.stringify(mask)};
    // any case, \ or \\ or / between the folder names
    const re = new RegExp(from.split(/[\\\\/]+/).map((p) => p.replace(/[.*+?^\${}()|[\\]]/g, "\\\\$&")).join("[\\\\\\\\/]+"), "gi");
    const fix = (t) => t.replace(re, to);
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) if (re.test(n.nodeValue)) { re.lastIndex = 0; n.nodeValue = fix(n.nodeValue); }
    document.querySelectorAll("input, textarea").forEach((e) => { re.lastIndex = 0; if (re.test(e.value)) { re.lastIndex = 0; e.value = fix(e.value); } re.lastIndex = 0; if (re.test(e.placeholder)) { re.lastIndex = 0; e.placeholder = fix(e.placeholder); } });
  })()`);
  if (shot.plain && lang !== "id") {
    const dir = join(README_OUT, lang);
    mkdirSync(dir, { recursive: true });
    const r = await b.send("Page.captureScreenshot", { format: "jpeg", quality: 82 });
    writeFileSync(join(dir, `${shot.name}.jpg`), Buffer.from(r.data, "base64"));
  }
  const missing = await js(b, `window.__man.mark(${JSON.stringify((shot.marks ?? []).map((m) => spec(m, lang)))})`);
  if (missing.length) console.warn(`  ! ${shot.name} (${lang}): no mark for ${missing.join(", ")}`);
  await sleep(250);
  let clip;
  if (shot.clip) {
    // one element, or several: the box around all of them
    const all = [];
    for (const c of [shot.clip].flat()) all.push(await js(b, `window.__man.rect(${JSON.stringify(spec(c, lang))})`));
    if (all.includes(null)) throw new Error(`${shot.name}: clip element not found`);
    const r = { ...all[0], x: Math.min(...all.map((a) => a.x)), y: Math.min(...all.map((a) => a.y)) };
    r.w = Math.max(...all.map((a) => a.x + a.w)) - r.x;
    r.h = Math.max(...all.map((a) => a.y + a.h)) - r.y;
    const pad = shot.clipPad ?? 16;
    const x = Math.max(0, r.x - pad);
    const y = Math.max(0, r.y - pad);
    // the screenshot clip is in page coordinates: add the scroll
    clip = { x: x + r.sx, y: y + r.sy, width: Math.min(width - x, r.w + 2 * pad), height: Math.min(height - y, r.h + 2 * pad, shot.clipMaxH ?? 1e9), scale: 1 };
  }
  // the browser gives no answer at all to an impossible cut-out
  if (clip && (clip.width <= 0 || clip.height <= 0)) throw new Error(`${shot.name}: what to cut out is outside the ${width} × ${height} page (scroll to it)`);
  const shotRes = await b.send("Page.captureScreenshot", { format: "jpeg", quality: 82, ...(clip ? { clip } : {}) });
  const dir = join(OUT, lang);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, `${shot.name}.jpg`), Buffer.from(shotRes.data, "base64"));
  for (const step of shot.after ?? []) if (step.js) await js(b, step.js);
}

async function pdf(b, doc, lang) {
  await navigate(b, `${BASE}/manual-print?doc=${doc}&lang=${lang}`);
  for (let i = 0; i < 300; i++) {
    if (await js(b, "window.__manualReady === true")) break;
    await sleep(200);
  }
  await sleep(500);
  const label = { ja: "AIKENSA 取扱説明書", id: "AIKENSA buku panduan" }[lang] ?? "AIKENSA user manual";
  const r = await b.send("Page.printToPDF", {
    printBackground: true,
    preferCSSPageSize: true,
    displayHeaderFooter: true,
    headerTemplate: "<span></span>",
    footerTemplate: `<div style="font-size:8px;width:100%;padding:0 14mm;display:flex;justify-content:space-between;color:#777;font-family:'Segoe UI','Yu Gothic UI',sans-serif"><span>${label}</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>`,
  }, 300);
  mkdirSync(OUT, { recursive: true });
  const file = join(OUT, `aikensa-manual-${doc}-${lang}.pdf`);
  writeFileSync(file, Buffer.from(r.data, "base64"));
  console.log(`pdf ${file}`);
}

async function setLang(b, lang) {
  await navigate(b, `${BASE}/help`);
  await js(b, `localStorage.setItem("aikensa.lang", ${JSON.stringify(lang)}); true`);
}

let b = await launch();
let failed = 0;

/** The picture, once more in a new browser when this one gave no answer. */
async function shootSafely(shot, lang) {
  try {
    await shoot(b, shot, lang);
  } catch (e) {
    if (!e.noAnswer) throw e;
    console.warn(`  ! ${lang}/${shot.name}: ${e.message}; once more in a new browser`);
    await b.close();
    b = await launch();
    await setLang(b, lang);
    await shoot(b, shot, lang);
  }
}

try {
  for (const lang of LANGS) {
    await setLang(b, lang);
    if (args.shots !== undefined || !args["no-shots"]) {
      for (const shot of SHOTS) {
        if (ONLY && !ONLY.has(shot.name)) continue;
        try {
          await shootSafely(shot, lang);
          console.log(`shot ${lang}/${shot.name}`);
        } catch (e) {
          failed++;
          console.error(`FAILED ${lang}/${shot.name}: ${e.message}`);
        }
      }
    }
    if (!args["no-pdf"] && !ONLY) for (const doc of ["worker", "engineer"]) await pdf(b, doc, lang);
  }
} finally {
  await b.close();
}
if (failed) {
  console.error(`${failed} shot(s) failed`);
  process.exit(1);
}
