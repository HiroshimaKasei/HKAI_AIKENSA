// The manual's pictures (scripts/manual.mjs takes them). Each shot: a page, optional steps (click / type / scroll /
// wait), red numbered marks on what the text explains, and optionally a clip to one element. Texts are given per
// language ({ ja, en }; Indonesian is looked up from en in the UI translations, or given as T(ja, en, id) where the
// text is not one UI string); a mark or clip finds an element by its visible text (case ignored) or by CSS.
// `before` / `after`: API calls before the page opens / after the picture (e.g. make and remove a draft part).
// `closest: CARD` climbs from the text to the card around it.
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
const focusField = (n) => ({
  js: `(() => { const i = [...document.querySelectorAll(".mantine-Modal-content input:not([type=hidden])")]
    .filter((e) => e.offsetParent && e.type !== "radio")[${n}]; i.focus(); i.click(); })()`,
  sleep: 300,
});
const capture = (prefix) => [
  { api: { path: "/api/acquisition/settings", body: { source: "part", part: DRAFT, prefix } } },
  { api: { path: "/api/acquisition/capture", method: "POST" } },
];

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
      { text: T("サーバー: 接続", "Server: Connected"), n: 2, at: "b" },
      { text: T("I/O: 接続", "I/O: Connected"), n: 3, at: "b" },
      { text: T("cam1: 稼働中", "cam1: Running"), n: 4, at: "b" },
      { text: T("説明書", "Manual"), n: 5, at: "b" },
      { text: "EN", closest: ".mantine-SegmentedControl-root", n: 6, at: "b" },
      { text: T("終了", "Quit"), closest: "button", n: 7, at: "b" },
    ],
  },
  {
    name: "w-menu",
    url: "/",
    clip: { css: NAV },
    clipPad: 0,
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
    marks: [
      { text: T("検査中の品番", "Part being inspected"), closest: CARD, n: 1, at: "tl" },
      { text: T("検査数", "Inspections"), closest: CARD, n: 2, at: "tl" },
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
    url: "/parts",
    settle: 5000,
    steps: [{ js: "window.scrollTo(0, 0)", sleep: 800 }], // the page scrolls to the selected card when it opens
    marks: [
      { text: T("選択中の品番", "Selected part"), closest: CARD, n: 1, at: "tl" },
      { text: T("選択中 (検査中の品番)", "Selected (being inspected)"), closest: CARD, n: 2, at: "tl" },
      { text: T("LH 左", "LH left"), n: 3, at: "r" },
    ],
    after: [{ api: { path: "/api/production/part", body: { recipe_id: PART } } }],
  },
  {
    name: "w-inspection",
    url: "/inspection",
    settle: 3000,
    steps: [
      { api: { path: "/api/settings/display", body: { result_hold_s: 0, result_line_width: 0.8 } } },
      { api: { path: "/api/production/trigger", method: "POST", body: {} }, sleep: 16000 },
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
    name: "w-inspection-bottom",
    url: "/inspection",
    settle: 3000,
    clip: { text: T("現在数", "Current count"), closest: CARD, up: 0 },
    clipPad: 340,
    marks: [
      { text: T("検査", "Inspect"), closest: "button", n: 1, at: "r" },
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
    name: "w-quit",
    url: "/",
    steps: [{ click: T("終了", "Quit") }],
    clip: { css: MODAL },
    clipPad: 24,
  },

  // ---------------------------------------------------------------- engineer
  { name: "e-setup", url: "/engineering/setup", settle: 3000 },
  {
    name: "e-settings-pc",
    url: "/settings?tab=pc",
    marks: [
      { text: T("号機名", "Station name"), closest: ".mantine-InputWrapper-root", n: 1, at: "l" },
    ],
  },
  { name: "e-settings-cameras", url: "/settings?tab=cameras", settle: 3500 },
  { name: "e-settings-image", url: "/settings?tab=image", settle: 3500 },
  { name: "e-settings-plc", url: "/settings?tab=plc" },
  { name: "e-settings-display", url: "/settings?tab=display" },
  { name: "e-settings-storage", url: "/settings?tab=storage" },
  { name: "e-settings-mysql", url: "/settings?tab=mysql" },
  { name: "e-settings-sam", url: "/settings?tab=sam" },
  { name: "e-settings-agents", url: "/settings?tab=agents" },
  // needs an open question: while this shot runs, let `aikensa mcp call select_part …` wait for an answer
  { name: "e-agent-question", url: "/inspection", settle: 2500, clip: { css: "[role=alertdialog]" }, clipPad: 12, skipWithout: "[role=alertdialog]" },
  { name: "e-calib-lens", url: "/engineering/calibration?tab=intrinsics", settle: 3500 },
  {
    name: "e-calib-lens-quality",
    url: "/engineering/calibration?tab=intrinsics",
    settle: 3500,
    steps: [{ scroll: T("のレンズキャリブレーション", "lens calibration —"), block: "start", by: -80, sleep: 2500 }],
  },
  { name: "e-calib-homography", url: "/engineering/calibration?tab=homography", settle: 3500 },
  { name: "e-calib-merge", url: "/engineering/calibration?tab=merge", settle: 4500 },
  { name: "e-io", url: "/io" },
  { name: "e-system", url: "/system" },
  { name: "e-parts-basic", url: `/engineering/parts?part=${PART}&ptab=basic`, settle: 3000 },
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
  { name: "e-parts-area", url: `/engineering/parts?part=${PART}&ptab=area`, settle: 4500 },
  {
    name: "e-parts-windows",
    url: `/engineering/parts?part=${PART}&ptab=area`,
    settle: 4500,
    steps: [{ scroll: T("ウィンドウ (部品画像の一部を見るステップ)", "Windows (steps that look"), block: "start", by: -80, sleep: 2500 }],
  },
  { name: "e-parts-clips", url: `/engineering/parts?part=${PART}&ptab=clips`, settle: 4500 },
  {
    name: "e-parts-pitch",
    url: `/engineering/parts?part=${PART}&ptab=clips`,
    settle: 4500,
    steps: [{ scroll: T("ピッチ規格と公差", "Pitch spec and tolerance"), block: "start", by: -80, sleep: 1500 }],
  },
  { name: "e-parts-detect", url: `/engineering/parts?part=${PART}&ptab=detect`, settle: 3000 },
  { name: "e-transfer", url: "/engineering/parts?tab=transfer", settle: 2500 },
  { name: "e-models-status", url: "/engineering/models?tab=status", settle: 3000 },
  { name: "e-models-import", url: `/engineering/models?tab=import&part=${encodeURIComponent(PART)}`, settle: 3000 },
  {
    name: "e-detection",
    url: `/engineering/detection?part=${encodeURIComponent(PART)}`,
    settle: 3000,
    steps: [
      { click: { text: T("検出する", "Detect"), closest: "button" }, sleep: 9000 },
      { scroll: T("検出する", "Detect"), block: "start", by: -90, sleep: 800 },
    ],
  },
  { name: "e-acquisition", url: "/engineering/acquisition", settle: 3500 },
];
export { PART_FILE };
