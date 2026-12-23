// The pictures of the AGC machine's manual (branch agc): same rules as scripts/manual-shots.mjs, taken by
// scripts/manual.mjs when --base is an AGC station. Use the scratch server of scripts/agc_manual_scene.py (drawn
// trays, checked by the real models) and send the trays (--run … --stay) before each language: `w-error` is taken
// last because it leaves an inspection error on the screens. Never on a real machine: some shots write PLC words.

const T = (ja, en, id) => (id === undefined ? { ja, en } : { ja, en, id });
const CARD = ".mantine-Card-root, .mantine-Paper-root";
const NAV = ".mantine-AppShell-navbar";
const HEADER = ".mantine-AppShell-header";
const MODAL = ".mantine-Modal-content";
const MAIN = { css: "main" };
const plc = (body) => ({ api: { path: "/api/agc/virtual-plc/fields", method: "POST", body } });
const nav = (ja, en, n) => ({ text: T(ja, en), within: { css: NAV }, closest: "a", n, at: "r" });
const card = (ja, en, n, at = "tl", id) => ({ text: T(ja, en, id), within: MAIN, closest: CARD, n, at });
// 設定 → 画質: a box on the white part of the tray (the pointer events of a drag), only the camera with settings
const AREA = `(async () => {
  Element.prototype.setPointerCapture = () => {};
  const panel = document.querySelector("[data-camera-panel]");
  [...panel.querySelectorAll("button")].find((b) => b.querySelector(".tabler-icon-marquee-2")).click();
  await new Promise((r) => setTimeout(r, 400));
  const svg = panel.querySelector("img + svg");
  const m = svg.getScreenCTM();
  const [w, h] = [svg.viewBox.baseVal.width, svg.viewBox.baseVal.height];
  for (const [type, x, y] of [["pointerdown", 0.3, 0.84], ["pointermove", 0.4, 0.86], ["pointerup", 0.5, 0.88]]) {
    const p = new DOMPoint(x * w, y * h).matrixTransform(m);
    svg.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: p.x, clientY: p.y, pointerId: 1 }));
    await new Promise((r) => setTimeout(r, 100));
  }
})()`;

export const AGC_SHOTS = [
  // ---------------------------------------------------------------- worker
  {
    name: "w-screen",
    url: "/inspection",
    settle: 3000,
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
      { text: T("PLC: 接続", "PLC: Connected"), n: 4, at: "b" },
      { text: T("cam1: 稼働中", "cam1: Running"), n: 5, at: "b" },
      { text: T("説明書", "Manual"), n: 6, at: "b" },
      { text: "EN", closest: ".mantine-SegmentedControl-root", n: 7, at: "b" },
      { text: T("終了", "Quit"), closest: "button", n: 8, at: "b" },
    ],
  },
  {
    name: "w-menu",
    url: "/",
    clip: { css: NAV },
    clipPad: 40, // room for the numbers
    clipMaxH: 310,
    marks: [
      nav("ダッシュボード", "Dashboard", 1),
      nav("品番選択", "Select part", 2),
      nav("検査", "Inspection", 3),
      nav("検査結果", "Results", 4),
    ],
  },
  {
    name: "w-inspection",
    url: "/inspection",
    settle: 3500,
    marks: [
      { text: T("品番", "Part"), within: MAIN, closest: CARD, n: 1, at: "tl" },
      { css: ".mantine-Badge-root[data-size=lg]", n: 2, at: "l" },
      card("テープ検査の結果", "Result of the tape check", 3, "tl", "Hasil cek tape"),
      { ...card("ロット", "Lot", 4, "tr"), nth: 1 }, // the first one is in the top row
      card("カウント補正", "Correct the counts", 5, "tr"),
      card("社員番号", "Employee no.", 6, "tr"),
      card("画面からの検査は", "An inspection from the screen", 7, "tr", "Pemeriksaan dari layar"),
      card("テープカメラ", "Tape camera", 8, "tr"),
    ],
  },
  { name: "w-tray", url: "/inspection", settle: 3500, clip: card("テープ検査の結果", "Result of the tape check", 0, "tl", "Hasil cek tape"), clipPad: 6, clipMaxH: 570 },
  { name: "w-parts", url: "/parts", settle: 2500 },
  { name: "w-results", url: "/results", settle: 2500 },
  {
    name: "w-results-detail",
    url: "/results",
    settle: 2500,
    steps: [{ js: "document.querySelector('main tbody tr').click()", sleep: 2500 }],
    clip: { css: MODAL },
    clipPad: 12,
  },
  {
    name: "w-dashboard",
    url: "/",
    settle: 2500,
    marks: [
      card("検査中の品番", "Part being inspected", 1),
      card("検査数", "Inspections", 2),
      card("不良率", "Defect rate", 3),
      card("出来高", "Output", 4),
      card("時間別の検査数", "Inspections per hour", 5),
      card("NG 理由", "NG reasons", 6),
      card("品番別", "By part", 7),
      card("最近のイベント", "Recent events", 8),
    ],
  },
  { name: "w-quit", url: "/", steps: [{ click: T("終了", "Quit") }], clip: { css: MODAL }, clipPad: 24 },

  // ---------------------------------------------------------------- engineer
  { name: "e-setup", url: "/engineering/setup", settle: 6000, size: [1680, 1900] },
  { name: "e-settings-pc", url: "/settings?tab=pc", marks: [{ css: "main .mantine-InputWrapper-root", n: 1, at: "l" }] },
  { name: "e-settings-cameras", url: "/settings?tab=cameras", settle: 3500 },
  { name: "e-settings-image", url: "/settings?tab=image", settle: 3500, steps: [{ js: AREA, sleep: 2500 }] },
  { name: "e-settings-agc", url: "/settings?tab=agc", settle: 2500, size: [1680, 1850] },
  { name: "e-settings-dio", url: "/settings?tab=dio", settle: 2500 },
  { name: "e-settings-storage", url: "/settings?tab=storage" },
  { name: "e-settings-mysql", url: "/settings?tab=mysql" },
  { name: "e-settings-lock", url: "/settings?tab=lock" }, // on a server without a password
  { name: "e-io", url: "/io", settle: 2500, size: [1680, 1500] },
  {
    name: "e-parts",
    url: "/engineering/parts",
    settle: 4000,
    marks: [
      { css: "main .mantine-Select-input, main .mantine-Input-input", n: 1, at: "l" },
      card("カメラ画像 (位置", "Camera picture (positions", 2, "tl", "Gambar kamera (posisi"),
      { text: T("検査する", "Check"), closest: CARD, n: 3, at: "tr" },
      { text: T("テスト (セット検査)", "Test (set check)", "Tes (cek set)"), closest: "button", n: 4, at: "tl" },
      { text: T("保存", "Save"), within: MAIN, closest: "button", n: 5, at: "tr" },
    ],
  },
  {
    name: "e-parts-test",
    url: "/engineering/parts",
    settle: 4000,
    steps: [{ click: T("テスト (セット検査)", "Test (set check)", "Tes (cek set)"), sleep: 9000 }],
    size: [1680, 1500],
  },
  { name: "e-models", url: "/engineering/models", settle: 3000 },
  { name: "e-acquisition", url: "/engineering/acquisition", settle: 3000 },
  { name: "e-system", url: "/system" },

  // last: a part number no part file has = every position NG, and the message on the screen
  {
    name: "w-error",
    url: "/inspection",
    settle: 2000,
    steps: [
      { ...plc({ instruction: 0 }), sleep: 800 },
      { ...plc({ part_number: 9 }), sleep: 800 },
      { ...plc({ instruction: 1 }), sleep: 5000 },
    ],
    after: [plc({ instruction: 0 }), plc({ part_number: 1 })],
  },
];
