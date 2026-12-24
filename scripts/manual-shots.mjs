// The manual's pictures (scripts/manual.mjs takes them). Each shot: a page, optional steps (click / type / scroll /
// wait), red numbered marks on what the text explains, and optionally a clip to one element. Texts are given per
// language ({ ja, en }; Indonesian is looked up from en in the UI translations, or given as T(ja, en, id) where the
// text is not one UI string); a mark or clip finds an element by its visible text (case ignored) or by CSS.
// `before` / `after`: API calls before the page opens / after the picture (e.g. make and remove a draft part).
// `size`: another window size. `clip: [a, b]`: the box around both.
// The shots of あい-ちゃん need her model and voice pack in the data folder (設定 → アシスタント): she is switched on for them
// and off again, so she is on no other picture. Her answers are the real ones: look at the pictures afterwards.
// `closest: CARD` climbs from the text to the card around it. `plain: true`: also a picture without the marks, for the
// README (docs/pictures/<ja|en>/<name>.jpg).
// Best server: 8 pretend cameras with image controls in two camera sets, PLC functions, an inspection layout L1, some results
// of today, no engineering password; the 日常点検 without a gauge, the calibration pages with the boards in view.
//
// The pictures in the text are referred to as img/<name>.jpg (frontend/src/help/*.md).

const T = (ja, en, id) => (id === undefined ? { ja, en } : { ja, en, id });
const CARD = ".mantine-Card-root, .mantine-Paper-root";
const NAV = ".mantine-AppShell-navbar";
const HEADER = ".mantine-AppShell-header";
const MODAL = ".mantine-Modal-content";

const PART = "828XXW0X0P/090P"; // a part with a clip chain, pitch table and a katabu window
const PART_FILE = "828XXW0X0P";

// 新規: a draft copied from PART, with one OK_ and one NG_ image from データ収集 (the draft is removed after the
// picture; its images stay in the data folder, so each run uses a new file name)
const DRAFT = `NEW_${Date.now().toString(36).toUpperCase()}`;
const PASSWORD = Math.random().toString(36).slice(2); // for the picture of the unlock screen, removed right after it
const focusField = (n) => ({
  js: `(() => { const i = [...document.querySelectorAll(".mantine-Modal-content input:not([type=hidden])")]
    .filter((e) => e.offsetParent && e.type !== "radio")[${n}]; i.focus(); i.click(); })()`,
  sleep: 300,
});
// the 拘束 / 梱包 question of a part that filled a bundle would cover the page
const NO_PROMPT = { js: "document.querySelector('.mantine-Modal-content button')?.click()", sleep: 800 };
// 設定 → 画質: a box on the white part of every camera (the pointer events of a drag)
const AREAS = `(async () => {
  Element.prototype.setPointerCapture = () => {};
  for (const panel of document.querySelectorAll("[data-camera-panel]")) {
    [...panel.querySelectorAll("button")].find((b) => b.querySelector(".tabler-icon-marquee-2")).click();
    await new Promise((r) => setTimeout(r, 400));
    const svg = panel.querySelector("img + svg");
    const m = svg.getScreenCTM();
    const [w, h] = [svg.viewBox.baseVal.width, svg.viewBox.baseVal.height];
    for (const [type, x, y] of [["pointerdown", 0.22, 0.335], ["pointermove", 0.39, 0.385], ["pointerup", 0.39, 0.385]]) {
      const p = new DOMPoint(x * w, y * h).matrixTransform(m);
      svg.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: p.x, clientY: p.y, pointerId: 1 }));
      await new Promise((r) => setTimeout(r, 100));
    }
  }
})()`;
// 設定 → カメラ: the lock on the number of cameras; five cameras fewer in the form (the buttons of the number box)
const UNLOCK_CAMERAS = { api: { path: "/api/this-pc/cameras/lock", body: { locked: false } } };
const LOCK_CAMERAS = { api: { path: "/api/this-pc/cameras/lock", body: { locked: true } } };
const FEWER_CAMERAS = `(async () => {
  const down = document.querySelectorAll(".mantine-NumberInput-control")[1];
  for (let i = 0; i < 5; i++) {
    for (const type of ["pointerdown", "mousedown", "mouseup"]) down.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0 }));
    await new Promise((r) => setTimeout(r, 200));
  }
})()`;
const capture = (prefix) => [
  { api: { path: "/api/acquisition/settings", body: { source: "part", part: DRAFT, prefix } } },
  { api: { path: "/api/acquisition/capture", method: "POST" } },
];

// あい-ちゃん: on for one shot, off after it
const AI = (enabled) => ({ api: { path: "/api/settings/local-ai", body: { enabled, operate: true, voice: true } } });
const AI_ON = [AI(true), { poll: { path: "/api/local-ai/status", has: ['"state":"ready"', '"voice":"ready"'] } }];
const CHAT = { css: ".aichan-window" };
// the window a bit higher than usual, so question and answer are both in the picture
const HIGH = { js: "Object.assign(document.querySelector('.aichan-window').style, { top: '60px', height: '800px' })", sleep: 300 };
const ask = (text) => [
  { click: { css: `${NAV} [aria-expanded]` }, sleep: 800 },
  HIGH,
  { js: "document.querySelector('.aichan-window textarea').focus()", sleep: 200 },
  { type: text, sleep: 300 },
  { key: "Enter", sleep: 1500 },
];
// a microphone that gives one short tone, "understood" as the text: the rest (answer, voice, bubble) is real
const say = (text) => `(async () => {
  const ctx = new AudioContext(), out = ctx.createMediaStreamDestination(), gain = ctx.createGain(), tone = ctx.createOscillator();
  gain.gain.value = 0; tone.connect(gain).connect(out); tone.start(); await ctx.resume();
  navigator.mediaDevices.getUserMedia = async () => out.stream;
  const real = window.fetch; let said = false;
  window.fetch = (url, opt) => {
    if (!String(url).includes("/local-ai/listen")) return real(url, opt);
    const body = JSON.stringify(said ? { called: false, text: null, yes: null } : { called: true, text: ${JSON.stringify(text)}, yes: null });
    said = true;
    return Promise.resolve(new Response(body, { headers: { "content-type": "application/json" } }));
  };
  window.__tone = () => { gain.gain.value = 0.3; setTimeout(() => (gain.gain.value = 0), 1200); };
})()`;

export const SHOTS = [
  // ---------------------------------------------------------------- worker
  {
    name: "w-screen",
    url: "/",
    marks: [
      { css: HEADER, n: 1, at: "l", pad: -2 },
      { css: NAV, n: 2, at: "r", pad: -2 },
      { css: "main", n: 3, at: "tr", pad: -6 },
    ],
  },
  {
    name: "w-header",
    url: "/",
    clip: { css: HEADER },
    clipPad: 20,
    marks: [
      { text: T("検査ソフト", "Inspection Software"), n: 1, at: "b" },
      { css: "[data-clock]", n: 2, at: "b" },
      { text: T("サーバー: 接続", "Server: Connected"), n: 3, at: "b" },
      { text: T("I/O: 接続", "I/O: Connected"), n: 4, at: "b" },
      { css: "[data-cameras]", n: 5, at: "b" },
      { text: T("説明書", "Manual"), n: 6, at: "b" },
      { text: "EN", closest: ".mantine-SegmentedControl-root", n: 7, at: "b" },
      { text: T("終了", "Quit"), closest: "button", n: 8, at: "b" },
    ],
  },
  {
    name: "w-menu",
    url: "/",
    clip: { css: NAV },
    clipPad: 46, // room for the numbers at the right edge
    clipMaxH: 330,
    marks: [
      { text: T("ダッシュボード", "Dashboard"), within: { css: NAV }, closest: "a", n: 1, at: "r" },
      { text: T("日常点検", "Daily check"), within: { css: NAV }, closest: "a", n: 2, at: "r" },
      { text: T("品番選択", "Select part"), within: { css: NAV }, closest: "a", n: 3, at: "r" },
      { text: T("検査", "Inspection"), within: { css: NAV }, closest: "a", n: 4, at: "r" },
      { text: T("検査結果", "Results"), within: { css: NAV }, closest: "a", n: 5, at: "r" },
    ],
  },
  {
    name: "w-dashboard",
    url: "/",
    plain: true,
    marks: [
      { text: T("検査中の品番", "Part being inspected"), closest: CARD, n: 1, at: "tl" },
      { text: T("検査数", "Inspections"), within: { css: "main" }, closest: CARD, n: 2, at: "tl" },
      { text: T("不良率", "Defect rate"), closest: CARD, n: 3, at: "tl" },
      { text: T("出来高", "Output"), closest: CARD, n: 4, at: "tl" },
      { text: T("時間別の検査数", "Inspections per hour"), closest: CARD, n: 5, at: "tl" },
      { text: T("NG 理由", "NG reasons"), closest: CARD, n: 6, at: "tl" },
    ],
  },
  {
    name: "w-dashboard-health",
    url: "/",
    steps: [{ scroll: { text: T("品番別", "By part") }, block: "center" }],
    marks: [
      { text: T("品番別", "By part"), closest: CARD, n: 1, at: "tl" },
      { text: T("最近のイベント", "Recent events"), closest: CARD, n: 2, at: "tl" },
    ],
  },
  {
    name: "w-daily",
    url: "/daily-check",
    settle: 3500,
    steps: [
      // no gauge on the table: NG, the example of the manual's text
      {
        js: "[...document.querySelectorAll('main button')].filter((b) => b.innerText.includes('①')).pop()?.click()",
        sleep: 7000,
      },
    ],
    marks: [
      { text: T("社員番号", "Employee no."), closest: CARD, n: 1, at: "tl" },
      { css: ".mantine-Stepper-root", n: 2, at: "tl" },
      { css: "main img", n: 3, at: "tl" },
      { text: T("拡大 (ライブ)", "zoom (live)"), contains: true, closest: CARD, n: 4, at: "tl" },
      { text: T("— 結果", "— result", "— hasil"), contains: true, closest: CARD, n: 5, at: "tl" },
    ],
    after: [{ api: { path: "/api/production/part", body: { recipe_id: PART } } }],
  },
  {
    name: "w-parts",
    before: [{ api: { path: "/api/production/part", body: { recipe_id: PART } } }],
    url: "/parts",
    settle: 5000,
    steps: [{ js: "window.scrollTo(0, 0)", sleep: 800 }], // the page scrolls to the selected card when it opens
    marks: [
      { text: T("選択中の品番", "Selected part", "Part terpilih"), closest: CARD, n: 1, at: "tl" },
      { text: T("選択中 (検査中の品番)", "Selected (being inspected)"), closest: CARD, n: 2, at: "tl" },
      { text: T("LH 左", "LH left"), n: 3, at: "r" },
    ],
    after: [{ api: { path: "/api/production/part", body: { recipe_id: PART } } }],
  },
  {
    name: "w-inspection",
    before: [{ api: { path: "/api/production/part", body: { recipe_id: PART } } }], // a single part, not a layout
    url: "/inspection",
    plain: true,
    settle: 3000,
    steps: [
      { api: { path: "/api/settings/display", body: { result_hold_s: 0, result_line_width: 0.8 } } },
      { api: { path: "/api/production/trigger", method: "POST", body: {} }, sleep: 16000 },
      NO_PROMPT,
      { click: { text: T("結果", "Result"), within: { css: "main" } }, sleep: 1500 },
    ],
    marks: [
      { css: "main h2, main [class*=Title]", n: 1, at: "l" },
      { text: T("品番変更", "Change part"), closest: "a,button", n: 2, at: "b" },
      { text: T("ライブ (部品の範囲)", "Live (part area)"), closest: CARD, n: 3, at: "tl" },
      { text: T("ピッチ", "Pitch"), closest: CARD, n: 4, at: "tl" },
      // the verdict card (OK / NG and the reason), whatever the reason is
      { css: 'main .mantine-Card-root[style*="text-align: center"]', n: 5, at: "tl" },
      { text: T("現在数", "Current count"), closest: CARD, n: 6, at: "tl" },
      { text: T("社員番号", "Employee no."), closest: CARD, n: 7, at: "tl" },
    ],
    after: [{ api: { path: "/api/settings/display", body: { result_hold_s: 3, result_line_width: 0.8 } } }],
  },
  {
    // needs an inspection layout L1 (検査ビルダー) with a part at every position; skipped without one
    name: "w-inspection-layout",
    before: [{ api: { path: "/api/production/part", body: { recipe_id: "layout:L1" } } }],
    url: "/inspection",
    settle: 3000,
    skipWithout: 'a[href="/engineering/layouts?id=L1"]',
    steps: [
      { api: { path: "/api/settings/display", body: { result_hold_s: 0, result_line_width: 0.8 } } },
      { api: { path: "/api/production/trigger", method: "POST", body: {} }, sleep: 16000 },
      NO_PROMPT,
      { click: { text: T("結果", "Result"), within: { css: "main" } }, sleep: 1500 },
    ],
    after: [
      { api: { path: "/api/settings/display", body: { result_hold_s: 3, result_line_width: 0.8 } } },
      { api: { path: "/api/production/part", body: { recipe_id: PART } } },
    ],
  },
  {
    name: "w-inspection-bottom",
    url: "/inspection",
    settle: 3000,
    clip: [
      { text: T("検査", "Inspect"), within: { css: "main" }, closest: "button" },
      { text: T("現在数", "Current count"), closest: CARD },
      { text: T("社員番号", "Employee no."), closest: CARD },
    ],
    clipPad: 24,
    marks: [
      { text: T("検査", "Inspect"), within: { css: "main" }, closest: "button", n: 1, at: "tl" },
      { text: "+1", closest: "button", n: 2, at: "b" },
      { text: T("現在数リセット", "Reset count"), closest: "button", n: 3, at: "b" },
      { text: T("PPMS（任意）", "PPMS (optional)"), n: 4, at: "l" },
    ],
  },
  {
    name: "w-no-inspector",
    url: "/inspection",
    settle: 2500,
    steps: [
      { js: "fetch('/api/production/operator',{method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify({inspector_id:'',ppms:''})})", sleep: 1500 },
      { click: { text: T("検査", "Inspect"), within: { css: "main" } }, sleep: 1500 },
      { js: "window.scrollTo(0, 0)", sleep: 600 },
    ],
    marks: [
      { text: T("社員番号が未入力です。", "Employee no. is not entered.", "No. karyawan belum diisi."), closest: ".mantine-Alert-root", n: 1, at: "tl" },
      { text: T("社員番号", "Employee no."), closest: CARD, n: 2, at: "tl" },
    ],
    after: [{ api: { path: "/api/production/operator", body: { inspector_id: "1001", ppms: "P-24001" } } }],
  },
  {
    name: "w-reset",
    url: "/inspection",
    settle: 2500,
    steps: [{ click: T("現在数リセット", "Reset count") }],
    clip: { css: MODAL },
    clipPad: 24,
  },
  {
    name: "w-results",
    url: "/results",
    marks: [
      { text: T("開始日", "From"), closest: CARD, n: 1, at: "tl" },
      { text: T("CSV ダウンロード", "Download CSV"), closest: "button,a", n: 2, at: "b" },
      { text: T("日時", "Time"), closest: CARD, n: 3, at: "tl" },
    ],
  },
  {
    name: "w-results-detail",
    url: "/results",
    steps: [{ click: { css: "tbody tr", nth: 0 }, sleep: 2000 }],
    clip: { css: MODAL },
    clipPad: 0,
  },
  {
    name: "w-export",
    url: "/inspection",
    settle: 2500,
    steps: [{ click: { text: T("画像を書き出す", "Export images"), closest: "button" }, sleep: 14000 }], // it counts the pictures
    clip: { css: MODAL },
    clipPad: 16,
  },
  {
    name: "w-assistant",
    before: AI_ON,
    url: "/results",
    settle: 3500,
    steps: [...ask(T("最後の NG の理由は？", "What do I do when a part is NG?", "Kenapa NG yang terakhir?")), { sleep: 15000 }, { click: { text: T("止める", "Stop"), within: CHAT, closest: "button" }, sleep: 900 }], // she reads it aloud
    clip: CHAT,
    clipPad: 42,
    marks: [
      { css: ".aichan-window textarea:not([aria-hidden])", n: 1, at: "l" },
      { text: T("送信", "Send"), within: CHAT, closest: "button", n: 2, at: "b" },
      { text: T("じっくり考える", "Think longer"), within: CHAT, closest: "label", n: 3, at: "b" },
    ],
    after: [AI(false)],
  },
  {
    name: "w-assistant-order",
    before: AI_ON,
    url: "/results",
    settle: 3500,
    steps: [
      ...ask(T("社員番号を 1002 にして", "Set the employee number to 1002", "Ubah nomor karyawan menjadi 1002")),
      { wait: { text: T("はい", "Yes"), within: CHAT }, ms: 15000, sleep: 600 },
    ],
    clip: CHAT,
    clipPad: 22,
    marks: [{ text: T("はい", "Yes"), within: CHAT, closest: "button", n: 1, at: "b" }],
    after: [AI(false)],
  },
  {
    name: "w-assistant-talk",
    before: AI_ON,
    url: "/results",
    settle: 4500,
    steps: [
      { js: T(say("今日は何本検査した？"), say("How many parts did we inspect today?"), say("Berapa part yang diinspeksi hari ini?")) },
      { click: { css: ".aichan-roam .aichan-mic" }, sleep: 1500 },
      { js: "window.__tone()", sleep: 6500 },
    ],
    clip: [{ css: ".aichan-roam" }, { css: ".aichan-bubble" }],
    clipPad: 26,
    marks: [{ css: ".aichan-roam .aichan-mic", n: 1, at: "b", pad: 2 }],
    after: [AI(false)],
  },
  {
    name: "w-quit",
    url: "/",
    steps: [{ click: T("終了", "Quit") }],
    clip: { css: MODAL },
    clipPad: 24,
  },

  // ---------------------------------------------------------------- engineer
  { name: "e-setup", url: "/engineering/setup", settle: 9000 },
  {
    name: "e-settings-pc",
    url: "/settings?tab=pc",
    marks: [
      { css: "main .mantine-InputWrapper-root", n: 1, at: "l" }, // the first field: 号機名
    ],
  },
  { name: "e-settings-cameras", url: "/settings?tab=cameras", settle: 3500 },
  // the number of cameras: best a PC with 8 cameras in two sets on the long board (and e-calib-homography there)
  {
    name: "e-camera-sets",
    before: [UNLOCK_CAMERAS],
    url: "/settings?tab=cameras",
    settle: 3500,
    size: [1680, 1700],
    after: [LOCK_CAMERAS],
    clip: { text: T("カメラの台数とカメラ構成", "Number of cameras and camera sets"), closest: CARD },
    clipPad: 12,
  },
  // these two: a PC with parts, some of them over the last cameras
  {
    name: "e-camera-unlock",
    url: "/settings?tab=cameras",
    settle: 3000,
    steps: [{ click: { text: T("変更する (ロックを解除)", "Change (unlock)"), closest: "button" }, sleep: 1200 }],
    clip: { css: MODAL },
    clipPad: 16,
  },
  {
    name: "e-camera-change",
    before: [UNLOCK_CAMERAS],
    url: "/settings?tab=cameras",
    settle: 3500,
    steps: [
      { js: FEWER_CAMERAS, sleep: 600 },
      { click: { text: T("保存して再起動", "Save and restart"), closest: "button" }, sleep: 3000 },
    ],
    after: [LOCK_CAMERAS], // nothing was saved
    clip: { css: MODAL },
    clipPad: 16,
  },
  // best with cameras that have image controls; the box lies on the white fixture of the sample pictures
  { name: "e-settings-image", url: "/settings?tab=image", settle: 3500, steps: [{ js: AREAS, sleep: 2500 }] },
  { name: "e-settings-plc", url: "/settings?tab=plc" },
  { name: "e-settings-display", url: "/settings?tab=display" },
  { name: "e-settings-metrics", url: "/settings?tab=metrics" },
  { name: "e-settings-share", url: "/settings?tab=share", settle: 2500 },
  { name: "e-settings-storage", url: "/settings?tab=storage" },
  { name: "e-settings-mysql", url: "/settings?tab=mysql" },
  // best with a shared folder as the source and one release (its connection code is not shown)
  {
    name: "e-settings-updates",
    url: "/settings?tab=updates",
    settle: 2500,
    size: [1680, 1300],
    steps: [{ js: "document.querySelectorAll('main code').forEach((c) => c.textContent.length > 80 && (c.textContent = c.textContent.slice(0, 15) + '…'))" }],
  },
  { name: "e-settings-sam", url: "/settings?tab=sam", settle: 6000 },
  { name: "e-settings-assistant", before: AI_ON, url: "/settings?tab=assistant", settle: 4000, size: [1680, 1920], after: [AI(false)] },
  {
    name: "e-settings-agents",
    before: [{ api: { path: "/api/settings/assistant", body: { enabled: true, test: true, operate: true } } }],
    url: "/settings?tab=agents",
    settle: 2500,
    after: [{ api: { path: "/api/settings/assistant", body: { enabled: false } } }],
  },
  { name: "e-settings-lock", url: "/settings?tab=lock" }, // on a server without a password
  {
    // what somebody without the password sees: a password for this picture only (this browser never entered it)
    name: "e-unlock",
    before: [{ api: { path: "/api/engineering/password", body: { new: PASSWORD } } }],
    url: "/engineering/parts",
    settle: 2500,
    after: [
      {
        js: `(async () => {
          const post = (path, body) => fetch("/api/engineering/" + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
          await post("unlock", { password: "${PASSWORD}" });
          await post("password/remove", { current: "${PASSWORD}" });
        })()`,
      },
    ],
  },
  // needs an open question: while this shot runs, let `aikensa mcp call select_part …` wait for an answer
  { name: "e-agent-question", url: "/inspection", settle: 2500, clip: { css: "[role=alertdialog]" }, clipPad: 12, skipWithout: "[role=alertdialog]" },
  { name: "e-calib-lens", url: "/engineering/calibration?tab=intrinsics", settle: 3500 },
  {
    name: "e-calib-lens-quality",
    url: "/engineering/calibration?tab=intrinsics",
    settle: 3500,
    steps: [{ scroll: { text: T("のレンズキャリブレーション", "lens calibration —", "bagian gambar yang sudah"), contains: true }, block: "start", by: -80, sleep: 2500 }],
  },
  { name: "e-calib-homography", url: "/engineering/calibration?tab=homography", settle: 3500 },
  { name: "e-calib-merge", url: "/engineering/calibration?tab=merge", settle: 4500 },
  { name: "e-io", url: "/io" },
  { name: "e-system", url: "/system" },
  { name: "e-parts-basic", url: `/engineering/parts?part=${PART}&ptab=basic`, settle: 3000, size: [1680, 1200] },
  {
    name: "e-variant-add",
    url: `/engineering/parts?part=${PART}&ptab=basic`,
    settle: 3000,
    steps: [{ click: { text: T("追加", "Add"), closest: "button" }, sleep: 1200 }],
    clip: { css: MODAL },
    clipPad: 16,
  },
  {
    name: "e-new-part",
    url: `/engineering/parts?part=${PART}&ptab=basic`,
    settle: 3000,
    steps: [
      { click: { text: T("新規", "New"), closest: "button" }, sleep: 1200 },
      focusField(0),
      { type: PART_FILE },
      { key: "ArrowDown", sleep: 200 },
      { key: "Enter", sleep: 500 },
      focusField(1),
      { type: "828XXW0X0P-N" },
      focusField(3),
      { type: T("新しい部品 (例)", "New part (example)"), sleep: 800 },
    ],
    clip: { css: MODAL },
    clipPad: 16,
  },
  {
    name: "e-part-draft",
    before: [
      {
        api: {
          path: "/api/part-files",
          method: "POST",
          body: {
            file_id: DRAFT,
            part_number: "828XXW0X0P-N",
            name_ja: "新しい部品 (例)",
            name_en: "New part (example)",
            customer: "MMC",
            vehicle: "M_5A45",
            source: PART,
          },
        },
      },
      ...capture("OK_"),
      ...capture("NG_"),
    ],
    url: `/engineering/parts?part=${DRAFT}&ptab=basic`,
    settle: 3000,
    steps: [
      { click: { text: T("テスト", "Test"), closest: "button" }, sleep: 12000 },
      { scroll: T("下書き — 公開までのチェックリスト", "Draft — checklist before publishing"), block: "start", by: -90, sleep: 800 },
    ],
    marks: [{ text: T("公開", "Publish"), closest: "button", n: 1 }],
    clip: { text: T("下書き — 公開までのチェックリスト", "Draft — checklist before publishing"), closest: CARD },
    clipPad: 12,
    after: [{ api: { path: `/api/part-files/${DRAFT}`, method: "DELETE" } }],
  },
  { name: "e-parts-area", url: `/engineering/parts?part=${PART}&ptab=area`, settle: 4500, size: [1680, 1300] },
  {
    name: "e-parts-windows",
    url: `/engineering/parts?part=${PART}&ptab=area`,
    settle: 4500,
    steps: [{ scroll: T("ウィンドウ (部品画像の一部を見るステップ)", "Windows (steps that look", "Jendela (langkah yang"), block: "start", by: -80, sleep: 2500 }],
  },
  { name: "e-parts-clips", url: `/engineering/parts?part=${PART}&ptab=clips`, settle: 4500, size: [1680, 1300] },
  {
    name: "e-parts-pitch",
    url: `/engineering/parts?part=${PART}&ptab=clips`,
    settle: 4500,
    steps: [{ scroll: T("ピッチ規格と公差", "Pitch spec and tolerance"), block: "start", by: -80, sleep: 1500 }],
  },
  { name: "e-parts-detect", url: `/engineering/parts?part=${PART}&ptab=detect`, settle: 3000 },
  { name: "e-transfer", url: "/engineering/parts?tab=transfer", settle: 2500 },
  { name: "e-parts-assets", url: "/engineering/parts?tab=assets", settle: 3500 },
  { name: "e-layouts", url: "/engineering/layouts?id=L1", settle: 5000, size: [1680, 1300] }, // needs a layout L1
  { name: "e-models-status", url: "/engineering/models?tab=status", settle: 3000 },
  { name: "e-models-import", url: `/engineering/models?tab=import&part=${encodeURIComponent(PART)}`, settle: 3000 },
  { name: "e-models-publish", url: "/engineering/models?tab=publish", settle: 2500 },
  {
    name: "e-detection",
    url: `/engineering/detection?part=${encodeURIComponent(PART)}`,
    settle: 3000,
    steps: [
      { click: { text: T("検出する", "Detect"), closest: "button" }, sleep: 9000 },
      { scroll: T("検出する", "Detect"), block: "start", by: -90, sleep: 800 },
    ],
  },
  {
    name: "e-acquisition",
    before: [{ api: { path: "/api/acquisition/settings", body: { source: "part", part: PART, prefix: "OK_" } } }, { api: { path: "/api/acquisition/capture", method: "POST" } }],
    url: "/engineering/acquisition",
    settle: 3500,
  },
];
export { PART_FILE };
