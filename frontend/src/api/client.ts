// Thin typed wrapper over the backend REST API.
// Types come from src/api/schema.d.ts, generated from the backend OpenAPI schema (`npm run gen:api`).
import type { components } from "./schema";

export type Schemas = components["schemas"];
export type PartVariants = Schemas["VariantsOut"];
export type ThisPc = Schemas["ThisPcOut"];
export type PartVariant = Schemas["VariantOut"];
export type VariantAddIn = Schemas["VariantAddIn"];
export type VariantIdentityIn = Schemas["VariantIdentityIn"];
export type PartTemplate = Schemas["PartTemplateOut"];
export type NewPartIn = Schemas["NewPartIn"];
export type NewPartOut = Schemas["NewPartOut"];
export type PartDraft = Schemas["DraftOut"];
export type PartDraftItem = Schemas["DraftItemOut"];
export type Status = Schemas["StatusOut"];
export type AgcStatus = Schemas["AgcStatusOut"];
export type AgcSettings = Schemas["AgcSettingsOut"];
export type AgcSettingsIn = Schemas["AgcSettingsIn"];
export type AgcRegisters = Schemas["AgcRegistersOut"];
export type AgcCounters = Schemas["AgcCountersOut"];
export type AgcPhase = Schemas["AgcInspectIn"]["phase"];
export type AgcRun = Schemas["AgcRunOut"];
export type AgcPartTest = Schemas["AgcPartTestOut"];
export type AgcPlcFields = Schemas["AgcPlcFieldsIn"];
/** Filters of the AGC 検査結果 page (empty = all). */
export interface AgcResultQuery {
  day_from?: string;
  day_to?: string;
  part_id?: string;
  phase?: string;
  trigger?: string;
  verdict?: "ok" | "ng" | "none";
  text?: string;
}
const agcQuery = (q: AgcResultQuery, extra: Record<string, string | number | undefined> = {}) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries({ ...q, ...extra })) if (v !== undefined && v !== "") p.set(k, String(v));
  return p.toString();
};
export const agcResultsCsvUrl = (q: AgcResultQuery) => `/api/agc/results.csv?${agcQuery(q)}`;
export const agcResultImageUrl = (runId: number, pos: number, kind: "nama" | "kekka") =>
  `/api/agc/results/${runId}/images/${pos}.jpg?kind=${kind}`;
export const agcMarkerUrl = (side: "left" | "right", source: "live" | AgcPhase, v: string | number = Date.now()) =>
  `/api/agc/markers/${side}.jpg?source=${source}&v=${encodeURIComponent(String(v))}`;
/** One position's picture: live (cut from a fresh frame) or the result of a phase; `v` defeats caching. */
export const agcStripUrl = (index: number, source: "live" | AgcPhase, v: string | number = Date.now()) =>
  `/api/agc/strips/${index}.jpg?source=${source}&v=${encodeURIComponent(String(v))}`;
export type Engineering = Schemas["EngineeringOut"];
export type AgentSettings = Schemas["AssistantSettingsOut"];
export type AgentSettingsIn = Required<Schemas["AssistantSettingsIn"]>;
export type AgentCard = Schemas["AssistantCardOut"];
export type AgentLogRow = Schemas["AssistantLogOut"];
export type LocalAi = Schemas["LocalAiOut"];
export type LocalAiModel = LocalAi["installed"][number];
export type LocalAiStatus = Schemas["LocalAiStatusOut"];
export type LocalAiIn = Required<Schemas["LocalAiIn"]>;
export type LocalAiInstall = Partial<Schemas["LocalAiInstallIn"]>;
export type HfModel = Schemas["HfModelOut"];
export type HfFiles = Schemas["HfFilesOut"];
export type CameraStatus = Schemas["CameraStatusOut"];
export type IoStatus = Schemas["IoStatusOut"];
export type SystemInfo = Schemas["SystemInfo"];
export type QuitInfo = Schemas["QuitInfo"];
export type AikensaEvent = Schemas["EventOut"];
export type Discover = Schemas["DiscoverOut"];
export type CalibrationStatus = Schemas["CalibrationStatusOut"];
export type Detection = Schemas["DetectionOut"];
export type CalibrationLayout = Schemas["CalibrationLayoutOut"];
export type Views = Schemas["ViewsOut"];
export type AddView = Schemas["AddViewOut"];
export type IntrinsicsSolve = Schemas["IntrinsicsSolveOut"];
export type HomographyResult = Schemas["HomographyOut"];
export type MergeInfo = Schemas["MergeInfoOut"];
export type MergeCapture = Schemas["MergeCaptureOut"];
export type MergedSample = Schemas["MergedSampleOut"];
export type MergeAdjust = Schemas["MergeAdjust"];
export type MergeAdjustInfo = Schemas["MergeAdjustOut"];
export type RecipeInfo = Schemas["RecipeInfoOut"];
export type CameraSettings = Schemas["CameraSettingsOut"];
export type CameraAssign = Schemas["CameraAssignIn"];
export type ModelAlias = Schemas["ModelAliasOut"];
export type ModelDetail = Schemas["ModelDetailOut"];
export type ModelInfo = Schemas["ModelInfoOut"];
export type PartModels = Schemas["PartModelsOut"];
export type PartStatus = Schemas["PartStatusOut"];
export type SetupStatus = Schemas["SetupOut"];
export type SetupStep = Schemas["SetupStepOut"];
export type SetupItem = Schemas["SetupItemOut"];
export type InspectionTest = Schemas["InspectionOut"];
export type InferenceSettings = Schemas["InferenceSettingsOut"];
export type InferenceStep = Schemas["InferenceStepOut"];
/** Trial values per step id (not saved): confidence 0-1, model input size (null = the trained size). */
/** Per step: conf / imgsz of a model step, margin_px / margin (box expansion) of a sam_refine step. */
export type StepValues = { conf?: number; imgsz?: number | null; margin_px?: number; margin?: number };
export type InferenceValues = Record<string, StepValues>;
/** Where the detection viewer takes its image from. */
export type TestSource =
  | { kind: "canvas" }
  | { kind: "sample"; sample: string }
  | { kind: "upload"; file: File; is: "part" | "canvas" };
export type PartRegions = Schemas["PartRegionsOut"];
export type WindowStep = Schemas["WindowStepOut"];
export type WindowShape = Schemas["WindowShapeIn"];
export type RegionTest = Schemas["RegionTestOut"];
export type Rect4 = [number, number, number, number];
export type WindowChecks = Schemas["WindowChecksOut"];
export type WindowCheck = Schemas["WindowCheckOut"];
export type WindowCheckIn = Schemas["WindowCheckIn"];
export type CameraControlsInfo = Schemas["CameraControlsOut"];
export type CameraControl = Schemas["CameraControlOut"];
export type CameraControlsIn = Schemas["CameraControlsIn"];
export type WhiteBalanceResult = Schemas["WhiteBalanceOut"];
export type AreaLevel = Schemas["AreaLevelOut"];
export type BrightnessMatchResult = Schemas["BrightnessMatchOut"];
export type WhiteTarget = Schemas["WbRatiosOut"];
export type DailyGate = Schemas["DailyGateOut"];
export type AssignIn = Schemas["AssignIn"];
export type AssignOut = Schemas["AssignOut"];
export type AliasDetail = Schemas["AliasDetailOut"];
export type Production = Schemas["ProductionStatusOut"];
export type PartTimer = Schemas["PartTimerOut"];
export type LastResult = Schemas["LastResultOut"];
export type Counters = Schemas["CountersOut"];
export type ResultRow = Schemas["ResultRowOut"];
export type ResultDetail = Schemas["ResultDetailOut"];
export type IoTiming = Schemas["IoTimingOut"];
export type MetricsSettings = Schemas["MetricsSettingsOut"];
export type DisplaySettings = Schemas["DisplaySettingsOut"];
export type ImageSettings = Schemas["ImageSettingsOut"];
export type SamSettings = Schemas["SamSettingsOut"];
export type ModelUpdates = Schemas["ModelUpdatesOut"];
export type ImageShare = Schemas["ImageShareOut"];
export type ImageShareIn = Schemas["ImageShareIn"];
export type ModelUpdateSlot = Schemas["ModelSlotOut"];
export type SamPartStep = Schemas["SamPartStepOut"];
export type ProductionSummary = Schemas["ProductionSummaryOut"];
export type PartRate = Schemas["PartRateOut"];
export type IoTimingIn = Schemas["IoTimingIn"];
export type MySqlSettings = Schemas["MySqlSettingsOut"];
export type MySqlSettingsIn = Schemas["MySqlSettingsIn"];
export type MySqlCheck = Schemas["MySqlCheckOut"];
export type PartOperator = Schemas["PartOperatorOut"];
export type PartOperatorIn = Schemas["PartOperatorIn"];
export type PitchSpec = Schemas["PitchSpecOut"];
export type LensQuality = Schemas["LensQualityOut"];
export type PartPitch = Schemas["PartPitchOut"];
export type PartPitchIn = Schemas["PartPitchIn"];
export type PartGeometry = Schemas["PartGeometryOut"];
export type PartGeometryIn = Schemas["PartGeometryIn"];
export type GeometryCopyIn = Schemas["GeometryCopyIn"];
export type GeometryCopy = Schemas["GeometryCopyOut"];
export type DailyCheck = Schemas["DailyCheckOut"];
export type Acquisition = Schemas["AcquisitionOut"];
export type AcquisitionSettings = Schemas["AcquisitionSettings"];
export type AcquisitionCapture = Schemas["AcquisitionCaptureOut"];
export type AcquisitionFile = Schemas["AcquisitionFileOut"];
export type AcquisitionFolder = Schemas["AcquisitionFolderOut"];
export type DailyPosition = Schemas["DailyPositionOut"];
export type ExportContents = Schemas["ExportContentsOut"];
export type ImportUpload = Schemas["ImportUploadOut"];
export type ClipChain = Schemas["ClipChainOut"];
export type ClipColumn = Schemas["ClipColumnOut"];
export type ClipCheck = Schemas["ClipCheckOut"];
export type ClipModel = Schemas["ClipModelOut"];
export type ClipChainPreview = Schemas["ClipChainPreviewOut"];
export type ClipChainTest = Schemas["ClipChainTestOut"];
export type ClipHeight = Schemas["ClipHeightOut"];
export type ClipEnds = Schemas["ClipEndsOut"];
export type ClipMarkings = Schemas["ClipMarkingsOut"];
export type ClipMarkItem = Schemas["ClipMarkItemOut"];
export type LinkCheckModelIn = Schemas["LinkCheckModelIn"];
export type LinkCheckModel = Schemas["LinkCheckModelOut"];
/** One edit of the clip chain (engine/clip_chain.py): ``op`` + its fields. */
export type ClipOp = { op: string } & Record<string, unknown>;
export type ClipChainEdit = { ops: ClipOp[]; variant_only: boolean };
export type ImportPlan = Schemas["ImportPlan"];
export type ImportChoice = Schemas["ImportChoice"];
export type ImportResult = Schemas["ImportResult"];
export type PartUpdates = Schemas["PartUpdatesOut"];
export type PartUpdateRow = Schemas["PartRowOut"];
export type PartTake = Schemas["TakeOut"];
export type PictureScope = "variant" | "file";
/** Unsaved adjustment previewed on the merged canvas. */
export interface AdjustDraft extends MergeAdjust {
  target: "profile" | "part";
  camera: string;
}
export type BoardKind = "intrinsic" | "template";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string, // a problem the page explains in its own words
  ) {
    super(message);
  }
}

/** Window events of エンジニアモード (hooks/useEngineering.ts): the server refused a call because engineering is
 * locked; something the user started is still running (counts like the mouse). */
export const LOCKED_EVENT = "aikensa-locked";
export const USED_EVENT = "aikensa-used";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    let code: string | undefined;
    try {
      const body = (await res.json()) as { detail?: unknown };
      const d = body.detail as { code?: unknown; message?: unknown } | string | undefined;
      if (d && typeof d === "object" && typeof d.code === "string" && typeof d.message === "string") {
        code = d.code;
        detail = d.message;
      } else if (d) detail = typeof d === "string" ? d : JSON.stringify(d);
    } catch {
      /* not JSON */
    }
    if (code === "locked") window.dispatchEvent(new Event(LOCKED_EVENT));
    throw new ApiError(res.status, detail, code);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

/** Pieces big files are sent in. The station window (WebView2) holds a request's whole body in memory, so a
 * 1 GB package sent in one request can blank the window; /api/uploads takes it piece by piece. */
const UPLOAD_PIECE = 8 * 1024 * 1024;

/** Send a file to /api/uploads in pieces; returns the upload id the importing endpoint takes (``?upload=``).
 * ``onProgress`` gets the fraction sent (0..1). */
export async function sendInPieces(file: Blob, onProgress?: (done: number) => void): Promise<string> {
  const { id } = await request<{ id: string; size: number }>("/api/uploads", { method: "POST" });
  try {
    for (let at = 0; at < file.size; at += UPLOAD_PIECE) {
      const piece = file.slice(at, Math.min(at + UPLOAD_PIECE, file.size));
      await request(`/api/uploads/${id}?offset=${at}`, {
        method: "PUT",
        body: piece,
        headers: { "Content-Type": "application/octet-stream" },
      });
      window.dispatchEvent(new Event(USED_EVENT)); // a long upload does not lock engineering half way
      onProgress?.(Math.min(1, (at + piece.size) / file.size));
    }
  } catch (err) {
    void fetch(`/api/uploads/${id}`, { method: "DELETE" }).catch(() => undefined);
    throw err;
  }
  return id;
}

/** What the AI assistant sends while it answers (one JSON line each). */
export type AssistantEvent =
  | { type: "state"; state: "reading" | "looking" | "thinking" | "asking" }
  | { type: "text"; text: string }
  | { type: "clear" | "stopped" }
  | { type: "looked_up"; command: string }
  | { type: "operated"; command: string; result: string }
  | { type: "page"; page: string; path: string }
  | { type: "waiting"; on: boolean }
  | { type: "done"; empty: boolean; held_back: number }
  | { type: "error"; message: string };

/** Ask the AI assistant; ``onEvent`` gets the answer piece by piece. Aborting stops the answer. */
export async function askAssistant(
  body: Schemas["LocalAiAskIn"],
  signal: AbortSignal,
  onEvent: (ev: AssistantEvent) => void,
): Promise<void> {
  const res = await fetch("/api/local-ai/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    const err = (await res.json().catch(() => ({}))) as { detail?: unknown };
    throw new ApiError(res.status, typeof err.detail === "string" ? err.detail : res.statusText);
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop() ?? "";
    for (const line of lines) if (line) onEvent(JSON.parse(line) as AssistantEvent);
  }
}

/** One spoken sentence (16 kHz, 16 bit, mono). Without her name nothing of it comes back. */
export async function listenLocalAi(sound: ArrayBuffer, language: string, expect: "name" | "question" | "answer") {
  const res = await fetch(`/api/local-ai/listen?language=${language}&expect=${expect}`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: sound,
  });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return (await res.json()) as Schemas["HeardOut"];
}

/** A sentence in her voice (WAV). */
export async function speakLocalAi(text: string, language: string): Promise<ArrayBuffer> {
  const res = await fetch("/api/local-ai/speak", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: text.slice(0, 600), language }),
  });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return res.arrayBuffer();
}

/** The calibration board as printed (gray PNG), ``px`` pixels per square. */
export const boardImageUrl = (board: BoardKind, px = 24) =>
  `/api/calibration/board/${board}.png?px=${px}`;

export const api = {
  status: () => request<Status>("/api/status"),
  agcStatus: () => request<AgcStatus>("/api/agc/status"),
  agcInspect: (phase: AgcPhase) =>
    request<void>("/api/agc/inspect", { method: "POST", body: JSON.stringify({ phase }) }),
  agcResults: (q: AgcResultQuery, before_id?: number, limit = 100) =>
    request<AgcRun[]>(`/api/agc/results?${agcQuery(q, { before_id, limit })}`),
  agcPart: (id: string) => request<Record<string, unknown>>(`/api/agc/parts/${encodeURIComponent(id)}`),
  saveAgcPart: (id: string, part: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/api/agc/parts/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(part),
    }),
  agcPartHistory: (id: string) => request<string[]>(`/api/agc/parts/${encodeURIComponent(id)}/history`),
  restoreAgcPart: (id: string, stamp: string) =>
    request<Record<string, unknown>>(
      `/api/agc/parts/${encodeURIComponent(id)}/history/${encodeURIComponent(stamp)}/restore`,
      { method: "POST" },
    ),
  testAgcPart: (part: Record<string, unknown>, phase: AgcPhase) =>
    request<AgcPartTest>("/api/agc/parts/test", { method: "POST", body: JSON.stringify({ part, phase }) }),
  agcMysqlPrepare: () =>
    request<Schemas["AgcMySqlPrepareOut"]>("/api/agc/mysql/prepare", { method: "POST" }),
  agcPlcFields: (fields: AgcPlcFields) =>
    request<void>("/api/agc/virtual-plc/fields", { method: "POST", body: JSON.stringify(fields) }),
  agcAdjust: (ok_delta: number, ng_delta: number) =>
    request<AgcCounters | null>("/api/agc/counters", {
      method: "POST",
      body: JSON.stringify({ ok_delta, ng_delta }),
    }),
  agcReset: () => request<AgcCounters | null>("/api/agc/counters/reset", { method: "POST" }),
  agcSettings: () => request<AgcSettings>("/api/agc/settings"),
  setAgcSettings: (body: AgcSettingsIn) =>
    request<AgcSettings>("/api/agc/settings", { method: "PUT", body: JSON.stringify(body) }),
  agcRegisters: () => request<AgcRegisters>("/api/agc/registers"),
  agcVirtualPlc: (words: Record<number, number>) =>
    request<void>("/api/agc/virtual-plc", { method: "POST", body: JSON.stringify({ words }) }),
  systemInfo: () => request<SystemInfo>("/api/system/info"),
  quitInfo: () => request<QuitInfo>("/api/system/quit"),
  quit: () => request<QuitInfo>("/api/system/quit", { method: "POST" }),
  /** A server from before the lock (updated on disk, not restarted yet) does not know this: open, as it is there. */
  engineering: () =>
    request<Engineering>("/api/engineering").catch((e: unknown): Engineering => {
      if (!(e instanceof ApiError && e.status === 404)) throw e;
      return { password_set: false, unlocked: true, lock_after_min: 15, min_length: 4, damaged: false, here: false };
    }),
  unlockEngineering: (password: string) =>
    request<Engineering>("/api/engineering/unlock", { method: "POST", body: JSON.stringify({ password }) }),
  lockEngineering: () => request<Engineering>("/api/engineering/lock", { method: "POST" }),
  touchEngineering: () => request<Engineering>("/api/engineering/touch", { method: "POST" }),
  setEngineeringPassword: (next: string, current: string | null) =>
    request<Engineering>("/api/engineering/password", { method: "PUT", body: JSON.stringify({ new: next, current }) }),
  removeEngineeringPassword: (current: string) =>
    request<Engineering>("/api/engineering/password/remove", { method: "POST", body: JSON.stringify({ current }) }),
  setEngineeringLockAfter: (lock_after_min: number) =>
    request<Engineering>("/api/engineering/lock-after", { method: "PUT", body: JSON.stringify({ lock_after_min }) }),
  station: () => request<Record<string, unknown>>("/api/station"),
  discoverCameras: () => request<Discover>("/api/cameras/discover"),
  trigger: () => request<{ count: number }>("/api/trigger", { method: "POST" }),
  setSimInput: (bit: number, value: boolean) =>
    request<void>(`/api/io/sim/inputs/${bit}`, {
      method: "POST",
      body: JSON.stringify({ value }),
    }),
  pulseSimInput: (bit: number, pulse_ms = 200) =>
    request<void>(`/api/io/sim/inputs/${bit}`, {
      method: "POST",
      body: JSON.stringify({ pulse_ms }),
    }),

  // calibration
  calibration: () => request<CalibrationStatus>("/api/calibration"),
  calibrationLayout: (profile: string) =>
    request<CalibrationLayout>(`/api/calibration/layout/${enc(profile)}`),
  calibrationRefresh: () =>
    request<string[]>("/api/calibration/refresh", { method: "POST" }),
  detect: (cam: string, board: BoardKind) =>
    request<Detection>(
      `/api/calibration/cameras/${enc(cam)}/detect?board=${board}`,
      { method: "POST" },
    ),
  views: (cam: string) =>
    request<Views>(`/api/calibration/cameras/${enc(cam)}/views`),
  addView: (cam: string) =>
    request<AddView>(`/api/calibration/cameras/${enc(cam)}/views`, {
      method: "POST",
    }),
  clearViews: (cam: string) =>
    request<Views>(`/api/calibration/cameras/${enc(cam)}/views`, {
      method: "DELETE",
    }),
  removeView: (cam: string, index: number) =>
    request<Views>(`/api/calibration/cameras/${enc(cam)}/views/${index}`, {
      method: "DELETE",
    }),
  lensQuality: (cam: string) =>
    request<LensQuality>(
      `/api/calibration/cameras/${enc(cam)}/intrinsics/quality`,
    ),
  solveIntrinsics: (cam: string, save: boolean) =>
    request<IntrinsicsSolve>(
      `/api/calibration/cameras/${enc(cam)}/intrinsics?save=${save}`,
      { method: "POST" },
    ),
  homography: (profile: string, cam: string, save: boolean) =>
    request<HomographyResult>(
      `/api/calibration/profiles/${enc(profile)}/cameras/${enc(cam)}/homography?save=${save}`,
      { method: "POST" },
    ),
  mergeInfo: (profile: string, part?: string | null) =>
    request<MergeInfo>(
      `/api/merge/${enc(profile)}${part ? `?part=${enc(part)}` : ""}`,
    ),
  mergeAdjust: (profile: string, part?: string | null) =>
    request<MergeAdjustInfo>(
      `/api/merge/${enc(profile)}/adjust${part ? `?part=${enc(part)}` : ""}`,
    ),
  setMergeAdjust: (
    profile: string,
    cam: string,
    adjust: MergeAdjust,
    part?: string | null,
  ) =>
    request<MergeAdjustInfo>(
      `/api/merge/${enc(profile)}/adjust/${enc(cam)}${part ? `?part=${enc(part)}` : ""}`,
      { method: "PUT", body: JSON.stringify(adjust) },
    ),
  parts: () => request<RecipeInfo[]>("/api/parts"),
  // a recipe id has a variant part ("828387YA6A/RH"): keep the slash, encode the pieces
  partModels: (id: string) =>
    request<PartModels>(`/api/parts/${partPath(id)}/models`),
  partStatus: () => request<PartStatus[]>("/api/part-status"),
  setup: () => request<SetupStatus>("/api/setup"),
  /** Run a part's recipe on an image: verdict, every step's output, annotated image. Nothing is stored or signalled. */
  testPart: (id: string, src: TestSource, values?: InferenceValues) => {
    const q = new URLSearchParams({ source: src.kind });
    if (values && Object.keys(values).length) q.set("values", JSON.stringify(values));
    if (src.kind === "sample") q.set("sample", src.sample);
    if (src.kind === "upload") q.set("upload_is", src.is);
    return request<InspectionTest>(`/api/parts/${partPath(id)}/test?${q.toString()}`, {
      method: "POST",
      ...(src.kind === "upload"
        ? { body: src.file, headers: { "Content-Type": "application/octet-stream" } }
        : {}),
    });
  },
  /** クリップ構成 (part file): clips, types, pitch columns, checks per clip. */
  clipChain: (id: string) => request<ClipChain>(`/api/parts/${partPath(id)}/clip-chain`),
  /** The chain after the edits + the part-file diff. Nothing is saved. */
  previewClipChain: (id: string, edit: ClipChainEdit) =>
    request<ClipChainPreview>(`/api/parts/${partPath(id)}/clip-chain/preview`, {
      method: "POST",
      body: JSON.stringify(edit),
    }),
  /** Saved into the part file (every station); undo = undoPartNominal. */
  saveClipChain: (id: string, edit: ClipChainEdit) =>
    request<ClipChain>(`/api/parts/${partPath(id)}/clip-chain`, { method: "PUT", body: JSON.stringify(edit) }),
  /** Link a checkpoint to a check's model slot + save the check's class mapping (dry_run: only report). */
  linkCheckModel: (id: string, body: LinkCheckModelIn) =>
    request<LinkCheckModel>(`/api/parts/${partPath(id)}/clip-chain/link-model`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** 試す with the unsaved edits: clips found, every check per clip, measured columns. */
  testClipChain: (id: string, src: TestSource, edit?: ClipChainEdit) => {
    const q = new URLSearchParams({ source: src.kind });
    if (edit && edit.ops.length) q.set("edit", JSON.stringify(edit));
    if (src.kind === "sample") q.set("sample", src.sample);
    if (src.kind === "upload") q.set("upload_is", src.is);
    return request<ClipChainTest>(`/api/parts/${partPath(id)}/clip-chain/test?${q.toString()}`, {
      method: "POST",
      ...(src.kind === "upload"
        ? { body: src.file, headers: { "Content-Type": "application/octet-stream" } }
        : {}),
    });
  },
  partRegions: (id: string) =>
    request<PartRegions>(`/api/parts/${partPath(id)}/regions`),
  windowChecks: (id: string) => request<WindowChecks>(`/api/parts/${partPath(id)}/window-checks`),
  addWindowCheck: (id: string, body: WindowCheckIn) =>
    request<WindowChecks>(`/api/parts/${partPath(id)}/window-checks`, { method: "POST", body: JSON.stringify(body) }),
  enableWindowCheck: (id: string, check: string, on: boolean) =>
    request<WindowChecks>(`/api/parts/${partPath(id)}/window-checks/${enc(check)}/enabled`, {
      method: "PUT",
      body: JSON.stringify({ on }),
    }),
  removeWindowCheck: (id: string, check: string) =>
    request<WindowChecks>(`/api/parts/${partPath(id)}/window-checks/${enc(check)}`, { method: "DELETE" }),
  setPartRegion: (id: string, step: string, rect: Rect4 | null) =>
    request<PartRegions>(`/api/parts/${partPath(id)}/regions/${enc(step)}`, {
      method: "PUT",
      body: JSON.stringify({ rect }),
    }),
  /** Padding of one window (border before the model sees it); saved in the part file. */
  setRegionPadding: (id: string, step: string, pad: number, padValue: number) =>
    request<PartRegions>(`/api/parts/${partPath(id)}/regions/${enc(step)}/padding`, {
      method: "PUT",
      body: JSON.stringify({ pad, pad_value: padValue }),
    }),
  /** Which part of the part image a step looks at (whole / strip / rectangle / around); part file. */
  setWindowShape: (id: string, step: string, shape: WindowShape) =>
    request<PartRegions>(`/api/parts/${partPath(id)}/regions/${enc(step)}/shape`, {
      method: "PUT",
      body: JSON.stringify(shape),
    }),
  testRegion: (
    id: string,
    step: string,
    rect: Rect4 | null,
    sample?: string | null,
    pad?: { pad: number; pad_value: number } | null,
    shape?: WindowShape | null,
  ) =>
    request<RegionTest>(
      `/api/parts/${partPath(id)}/regions/${enc(step)}/test${sample ? `?sample=${enc(sample)}` : ""}`,
      { method: "POST", body: JSON.stringify({ rect, ...(shape ? { shape } : {}), ...(pad ?? {}) }) },
    ),
  models: () => request<ModelAlias[]>("/api/models"),
  modelDetail: (alias: string) =>
    request<ModelDetail>(`/api/models/detail?alias=${enc(alias)}`),
  allCheckpoints: () => request<ModelDetail[]>("/api/models/all"),
  /** Upload a .pt checkpoint (raw body; the server stores it by SHA-256 and reads its classes). */
  importModel: async (file: File, onProgress?: (done: number) => void) => {
    const upload = await sendInPieces(file, onProgress);
    return request<ModelDetail>(`/api/models/import?filename=${enc(file.name)}&upload=${upload}`, {
      method: "POST",
    });
  },
  assignModel: (body: AssignIn) =>
    request<AssignOut>("/api/models/assign", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** A part leaves the model slot it shares and gets its own, with an earlier model of that slot. */
  ownModelSlot: (body: { file_id: string; alias: string }) =>
    request<Schemas["OwnSlotOut"]>("/api/models/own-slot", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  aliasDetail: (alias: string) =>
    request<AliasDetail>(`/api/models/alias?alias=${enc(alias)}`),

  // settings
  cameraSettings: () => request<CameraSettings>("/api/settings/cameras"),
  setCameraSettings: (body: CameraAssign) =>
    request<CameraSettings>("/api/settings/cameras", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  whiteBalanceArea: (cameraId: string, rect: [number, number, number, number], white: WhiteTarget) =>
    request<WhiteBalanceResult>(`/api/settings/cameras/${enc(cameraId)}/white-balance`, {
      method: "POST",
      body: JSON.stringify({ rect, white, save: true }),
    }),
  cameraArea: (cameraId: string, [x, y, w, h]: [number, number, number, number]) =>
    request<AreaLevel>(`/api/settings/cameras/${enc(cameraId)}/area?x=${x}&y=${y}&w=${w}&h=${h}`),
  matchBrightnessArea: (cameraId: string, rect: [number, number, number, number], target: number, by: "gain" | "exposure") =>
    request<BrightnessMatchResult>(`/api/settings/cameras/${enc(cameraId)}/brightness-match`, {
      method: "POST",
      body: JSON.stringify({ rect, target, by }),
    }),
  dailyGate: () => request<DailyGate>("/api/daily-check/status"),
  setDailyRule: (required: boolean, hours: number) =>
    request<DailyGate>("/api/daily-check/rule", { method: "PUT", body: JSON.stringify({ required, hours }) }),
  cameraControls: (cameraId: string) =>
    request<CameraControlsInfo>(
      `/api/settings/cameras/${enc(cameraId)}/controls`,
    ),
  setCameraControls: (cameraId: string, body: CameraControlsIn) =>
    request<CameraControlsInfo>(
      `/api/settings/cameras/${enc(cameraId)}/controls`,
      {
        method: "PUT",
        body: JSON.stringify(body),
      },
    ),
  /** SAM 2 of this PC: chosen model, parts' SAM slots, download in progress, every part's box expansion. */
  samSettings: () => request<SamSettings>("/api/settings/sam"),
  setSamSettings: (model: string | null, auto_download: boolean) =>
    request<SamSettings>("/api/settings/sam", {
      method: "PUT",
      body: JSON.stringify({ model, auto_download }),
    }),
  /** Download (unless this PC has it) in the background, then link to every SAM slot. */
  applySam: (model?: string) =>
    request<SamSettings>("/api/settings/sam/apply", {
      method: "POST",
      body: JSON.stringify({ model: model ?? null }),
    }),
  cancelSam: () => request<SamSettings>("/api/settings/sam/cancel", { method: "POST" }),
  imageShare: () => request<ImageShare>("/api/image-share"),
  setImageShare: (body: ImageShareIn) =>
    request<ImageShare>("/api/image-share", { method: "PUT", body: JSON.stringify(body) }),
  testImageShare: () => request<Schemas["ShareTestOut"]>("/api/image-share/test", { method: "POST" }),
  openCollectedImages: () => request<void>("/api/image-share/open-folder", { method: "POST" }),
  imageShareNow: () => request<ImageShare>("/api/image-share/now", { method: "POST" }),
  modelUpdates: () => request<ModelUpdates>("/api/model-updates"),
  setModelUpdates: (body: { source: string | null; auto_update: boolean; token?: string | null }) =>
    request<ModelUpdates>("/api/model-updates/settings", { method: "PUT", body: JSON.stringify(body) }),
  connectModelUpdates: (code: string) =>
    request<ModelUpdates>("/api/model-updates/connect", { method: "POST", body: JSON.stringify({ code }) }),
  becomePublisher: (name: string) =>
    request<ModelUpdates>("/api/model-updates/publisher", { method: "POST", body: JSON.stringify({ name }) }),
  testModelUpdates: () => request<Schemas["TestOut"]>("/api/model-updates/test", { method: "POST" }),
  checkModelUpdates: () => request<ModelUpdates>("/api/model-updates/check", { method: "POST" }),
  installModelUpdates: (aliases: string[] = []) =>
    request<ModelUpdates>("/api/model-updates/install", { method: "POST", body: JSON.stringify({ aliases }) }),
  cancelModelUpdates: () => request<ModelUpdates>("/api/model-updates/cancel", { method: "POST" }),
  modelGoBack: (aliases: string[]) =>
    request<ModelUpdates>("/api/model-updates/back", { method: "POST", body: JSON.stringify({ aliases }) }),
  publishableModels: () => request<Schemas["PublishRowOut"][]>("/api/model-updates/publishable"),
  publishModels: (aliases: string[], note: string) =>
    request<ModelUpdates>("/api/model-updates/publish", { method: "POST", body: JSON.stringify({ aliases, note }) }),
  // アセット管理: part settings on the model repository
  partUpdates: (q: { check?: boolean; publishing?: boolean } = {}) =>
    request<PartUpdates>(`/api/part-updates?check=${!!q.check}&publishing=${!!q.publishing}`),
  takePart: (file_id: string, number?: number) =>
    request<PartTake>("/api/part-updates/take", {
      method: "POST",
      body: JSON.stringify({ file_id, number: number ?? null }),
    }),
  applyPartTake: (token: string, choice: Schemas["TakeChoiceIn"]) =>
    request<Schemas["TakenOut"]>(`/api/part-updates/take/${enc(token)}/apply`, {
      method: "POST",
      body: JSON.stringify(choice),
    }),
  archiveParts: (file_ids: string[]) =>
    request<Schemas["PublishedOut"]>("/api/part-updates/archive", { method: "POST", body: JSON.stringify({ file_ids }) }),
  restoreParts: (file_ids: string[]) =>
    request<Schemas["PublishedOut"]>("/api/part-updates/restore", { method: "POST", body: JSON.stringify({ file_ids }) }),
  deleteParts: (file_ids: string[]) =>
    request<Schemas["PublishedOut"]>("/api/part-updates/delete", { method: "POST", body: JSON.stringify({ file_ids }) }),
  publishParts: (file_ids: string[], note: string) =>
    request<Schemas["PublishedOut"]>("/api/part-updates/publish", {
      method: "POST",
      body: JSON.stringify({ file_ids, note }),
    }),
  imageSettings: () => request<ImageSettings>("/api/settings/images"),
  setImageSettings: (keep_images_days: number | null) =>
    request<ImageSettings>("/api/settings/images", {
      method: "PUT",
      body: JSON.stringify({ keep_images_days }),
    }),
  // the local AI assistant
  localAiStatus: () => request<LocalAiStatus>("/api/local-ai/status"),
  forgetLocalAi: (id: string) => request<void>(`/api/local-ai/conversations/${enc(id)}`, { method: "DELETE" }),
  installLocalAiVoice: () => request<LocalAi>("/api/local-ai/voice", { method: "POST" }),
  installLocalAiEars: (id: string) => request<LocalAi>(`/api/local-ai/ears/${enc(id)}`, { method: "POST" }),
  startLocalAi: () => request<LocalAiStatus>("/api/local-ai/start", { method: "POST" }),
  localAi: () => request<LocalAi>("/api/settings/local-ai"),
  setLocalAi: (body: LocalAiIn) =>
    request<LocalAi>("/api/settings/local-ai", { method: "PUT", body: JSON.stringify(body) }),
  installLocalAi: (body: LocalAiInstall) =>
    request<LocalAi>("/api/local-ai/models", { method: "POST", body: JSON.stringify(body) }),
  testLocalAi: (id: string) => request<LocalAi>(`/api/local-ai/models/${enc(id)}/test`, { method: "POST" }),
  useLocalAi: (id: string) => request<LocalAi>(`/api/local-ai/models/${enc(id)}/use`, { method: "POST" }),
  undoLocalAi: () => request<LocalAi>("/api/local-ai/undo", { method: "POST" }),
  removeLocalAi: (id: string) => request<LocalAi>(`/api/local-ai/models/${enc(id)}`, { method: "DELETE" }),
  cancelLocalAiJob: () => request<LocalAi>("/api/local-ai/job/cancel", { method: "POST" }),
  searchHf: (q: string) => request<HfModel[]>(`/api/local-ai/hf?q=${encodeURIComponent(q)}`),
  hfFiles: (repo: string) => request<HfFiles>(`/api/local-ai/hf/files?repo=${encodeURIComponent(repo)}`),
  assistantSettings: () => request<AgentSettings>("/api/settings/assistant"),
  setAssistantSettings: (body: AgentSettingsIn) =>
    request<AgentSettings>("/api/settings/assistant", { method: "PUT", body: JSON.stringify(body) }),
  assistantPending: () => request<AgentCard | null>("/api/assistant/pending"),
  assistantAnswer: (id: string, yes: boolean) =>
    request<void>("/api/assistant/answer", { method: "POST", body: JSON.stringify({ id, yes }) }),
  assistantLog: () => request<AgentLogRow[]>("/api/assistant/log?limit=100"),
  assistantScreen: (body: Schemas["AssistantScreenIn"]) =>
    request<void>("/api/assistant/screen", { method: "POST", body: JSON.stringify(body) }),
  displaySettings: () => request<DisplaySettings>("/api/settings/display"),
  setDisplaySettings: (result_hold_s: number | null, result_line_width: number | null) =>
    request<DisplaySettings>("/api/settings/display", {
      method: "PUT",
      body: JSON.stringify({ result_hold_s, result_line_width }),
    }),
  metricsSettings: () => request<MetricsSettings>("/api/settings/metrics"),
  setMetricsSettings: (idle_gap_min: number | null) =>
    request<MetricsSettings>("/api/settings/metrics", {
      method: "PUT",
      body: JSON.stringify({ idle_gap_min }),
    }),
  ioTiming: () => request<IoTiming>("/api/settings/io"),
  setIoTiming: (body: IoTimingIn) =>
    request<IoTiming>("/api/settings/io", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  setIoAddress: (body: Schemas["IoAddressIn"]) =>
    request<IoTiming>("/api/settings/io/address", { method: "PUT", body: JSON.stringify(body) }),
  setDio: (body: Schemas["DioIn"]) =>
    request<IoTiming>("/api/settings/io/dio", { method: "PUT", body: JSON.stringify(body) }),
  setIoOutputs: (outputs: Schemas["IoOutputsBits"] | null) =>
    request<IoTiming>("/api/settings/io/outputs", { method: "PUT", body: JSON.stringify({ outputs }) }),
  testIoAddress: (body: Schemas["IoTestIn"]) =>
    request<Schemas["IoTestOut"]>("/api/settings/io/test", { method: "POST", body: JSON.stringify(body) }),
  mysqlSettings: () => request<MySqlSettings>("/api/settings/mysql"),
  thisPc: () => request<ThisPc>("/api/this-pc"),
  setThisPc: (body: Schemas["ThisPcIn"]) =>
    request<ThisPc>("/api/this-pc", { method: "PUT", body: JSON.stringify(body) }),
  setThisPcTemplate: (body: Schemas["ThisPcTemplateIn"]) =>
    request<ThisPc>("/api/this-pc/template", { method: "PUT", body: JSON.stringify(body) }),
  setMysqlSettings: (body: MySqlSettingsIn) =>
    request<MySqlSettings>("/api/settings/mysql", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  checkMysql: (body: Schemas["MySqlCheckIn"]) =>
    request<MySqlCheck>("/api/settings/mysql/check", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  setPartPicture: (recipeId: string, file: File, scope: PictureScope) =>
    request<RecipeInfo>(
      `/api/parts/${partPath(recipeId)}/thumbnail?scope=${scope}`,
      {
        method: "PUT",
        body: file,
        headers: { "Content-Type": "application/octet-stream" },
      },
    ),
  deletePartPicture: (recipeId: string, scope: PictureScope) =>
    request<RecipeInfo>(
      `/api/parts/${partPath(recipeId)}/thumbnail?scope=${scope}`,
      { method: "DELETE" },
    ),
  partPitch: (recipeId: string) =>
    request<PartPitch>(`/api/parts/${partPath(recipeId)}/pitch`),
  setPartPitch: (recipeId: string, body: PartPitchIn) =>
    request<PartPitch>(`/api/parts/${partPath(recipeId)}/pitch`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Nominal values, saved into the part file (every station). */
  setPartNominal: (recipeId: string, spec: number[]) =>
    request<PartPitch>(`/api/parts/${partPath(recipeId)}/nominal`, {
      method: "PUT",
      body: JSON.stringify({ spec }),
    }),
  /** Model input size and confidence of the part's AI steps (part file). */
  partInference: (recipeId: string) =>
    request<InferenceSettings>(`/api/parts/${partPath(recipeId)}/inference`),
  /** Saved into the part file (every station); undo = undoPartNominal (the file's last change). */
  /** ``note`` (備考): leave out to keep it, "" removes it. */
  setPartInference: (
    recipeId: string,
    step: string,
    values: StepValues,
    note?: string,
  ) =>
    request<InferenceSettings>(`/api/parts/${partPath(recipeId)}/inference/${enc(step)}`, {
      method: "PUT",
      body: JSON.stringify(note === undefined ? { values } : { values, note }),
    }),
  /** A part that comes with the program: drop this PC's values of a step (the program's apply again). */
  resetPartInference: (recipeId: string, step: string) =>
    request<InferenceSettings>(`/api/parts/${partPath(recipeId)}/inference/${enc(step)}/local`, {
      method: "DELETE",
    }),
  /** A part's crop / scale / window values left on this PC: into the part file, or dropped. */
  partLocalSettings: (recipeId: string, action: "adopt" | "discard") =>
    request<PartGeometry>(`/api/parts/${partPath(recipeId)}/local-settings`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  partVariants: (fileId: string) => request<PartVariants>(`/api/part-files/${enc(fileId)}/variants`),
  addPartVariant: (fileId: string, body: VariantAddIn) =>
    request<PartVariants>(`/api/part-files/${enc(fileId)}/variants`, { method: "POST", body: JSON.stringify(body) }),
  editPartVariant: (fileId: string, vid: string, body: VariantIdentityIn) =>
    request<PartVariants>(`/api/part-files/${enc(fileId)}/variants/${enc(vid)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  removePartVariant: (fileId: string, vid: string) =>
    request<PartVariants>(`/api/part-files/${enc(fileId)}/variants/${enc(vid)}`, { method: "DELETE" }),
  reorderPartVariants: (fileId: string, order: string[]) =>
    request<PartVariants>(`/api/part-files/${enc(fileId)}/variants-order`, {
      method: "PUT",
      body: JSON.stringify({ order }),
    }),
  resetPartVariantValue: (fileId: string, vid: string, path: string[]) =>
    request<PartVariants>(
      `/api/part-files/${enc(fileId)}/variants/${enc(vid)}/override?path=${enc(path.join("."))}`,
      { method: "DELETE" },
    ),
  splitPartVariant: (fileId: string, vid: string, newFileId: string) =>
    request<PartVariants>(`/api/part-files/${enc(fileId)}/variants/${enc(vid)}/split`, {
      method: "POST",
      body: JSON.stringify({ file_id: newFileId }),
    }),
  /** 新規: templates, a new part file (a draft), its checklist / test, 公開, removing a draft. */
  partTemplates: () => request<PartTemplate[]>("/api/part-templates"),
  createPart: (body: NewPartIn) =>
    request<NewPartOut>("/api/part-files", { method: "POST", body: JSON.stringify(body) }),
  partDraft: (fileId: string) => request<PartDraft>(`/api/part-files/${enc(fileId)}/draft`),
  testPartDraft: (fileId: string) =>
    request<PartDraft>(`/api/part-files/${enc(fileId)}/draft/test`, { method: "POST" }),
  publishPart: (fileId: string) => request<PartDraft>(`/api/part-files/${enc(fileId)}/publish`, { method: "POST" }),
  deletePart: (fileId: string) =>
    request<{ moved_to: string }>(`/api/part-files/${enc(fileId)}`, { method: "DELETE" }),
  deletedParts: () => request<Schemas["DeletedPartOut"][]>("/api/deleted-parts"),
  restorePart: (fileId: string, stamp: string) =>
    request<{ restored_to: string }>(`/api/deleted-parts/${enc(fileId)}/${enc(stamp)}/restore`, { method: "POST" }),
  removeDraft: (fileId: string) =>
    request<{ moved_to: string }>(`/api/part-files/${enc(fileId)}`, { method: "DELETE" }),
  /** 元に戻す on the variants card: the part file's last change; the inspected part follows. */
  undoPartFile: (fileId: string) =>
    request<PartVariants>(`/api/part-files/${enc(fileId)}/undo`, { method: "POST" }),
  undoPartNominal: (recipeId: string) =>
    request<PartPitch>(`/api/parts/${partPath(recipeId)}/nominal/undo`, {
      method: "POST",
    }),
  partGeometry: (recipeId: string) =>
    request<PartGeometry>(`/api/parts/${partPath(recipeId)}/geometry`),
  copyPartGeometry: (recipeId: string, body: GeometryCopyIn) =>
    request<GeometryCopy[]>(`/api/parts/${partPath(recipeId)}/geometry/copy`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  setPartGeometry: (recipeId: string, body: PartGeometryIn) =>
    request<PartGeometry>(`/api/parts/${partPath(recipeId)}/geometry`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  dailyCheck: () => request<DailyCheck>("/api/daily-check"),
  acquisition: () => request<Acquisition>("/api/acquisition"),
  setAcquisition: (body: AcquisitionSettings) =>
    request<Acquisition>("/api/acquisition/settings", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  acquire: () =>
    request<AcquisitionCapture>("/api/acquisition/capture", { method: "POST" }),
  armAcquisition: (on: boolean) =>
    request<Schemas["AcquisitionArmOut"]>("/api/acquisition/arm", {
      method: "POST",
      body: JSON.stringify({ on }),
    }),
  acquisitionRecent: (limit = 24) =>
    request<AcquisitionFile[]>(`/api/acquisition/recent?limit=${limit}`),
  acquisitionFolders: () =>
    request<AcquisitionFolder[]>("/api/acquisition/folders"),
  browseFolders: (path: string | null) =>
    request<Schemas["AcquisitionBrowseOut"]>(
      `/api/acquisition/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`,
    ),
  transferContents: (q: ExportQuery) =>
    request<ExportContents>(`/api/transfer/contents?${exportQuery(q)}`),
  uploadPackage: async (file: File, onProgress?: (done: number) => void) => {
    const upload = await sendInPieces(file, onProgress);
    return request<ImportUpload>(`/api/transfer/import?filename=${enc(file.name)}&upload=${upload}`, {
      method: "POST",
    });
  },
  applyPackage: (token: string, body: ImportChoice) =>
    request<ImportResult>(`/api/transfer/import/${enc(token)}/apply`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  discardPackage: (token: string) =>
    request<void>(`/api/transfer/import/${enc(token)}`, { method: "DELETE" }),
  partOperator: (recipeId: string) =>
    request<PartOperator>(`/api/parts/${partPath(recipeId)}/operator`),
  setPartOperator: (recipeId: string, body: PartOperatorIn) =>
    request<PartOperator>(`/api/parts/${partPath(recipeId)}/operator`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  setPartResultHold: (recipeId: string, body: { seconds?: number | null; pc_default?: boolean }) =>
    request<PartOperator>(`/api/parts/${partPath(recipeId)}/result-hold`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  setPartTimer: (recipeId: string, body: Schemas["PartTimerSettings"]) =>
    request<PartOperator>(`/api/parts/${partPath(recipeId)}/timer`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  mergeSamples: (profile: string) =>
    request<MergedSample[]>(`/api/merge/${enc(profile)}/samples`),
  mergeCapture: (profile: string) =>
    request<MergeCapture>(`/api/merge/${enc(profile)}/capture`, {
      method: "POST",
    }),

  // production (operator screen)
  production: () => request<Production>("/api/production"),
  productionParts: () => request<RecipeInfo[]>("/api/production/parts"),
  productionSummary: (day?: string) =>
    request<ProductionSummary>(
      `/api/production/summary${day ? `?day=${encodeURIComponent(day)}` : ""}`,
    ),
  selectPart: (recipe_id: string | null) =>
    request<Production>("/api/production/part", {
      method: "PUT",
      body: JSON.stringify({ recipe_id }),
    }),
  setOperator: (inspector_id: string | null, ppms: string | null) =>
    request<Production>("/api/production/operator", {
      method: "PUT",
      body: JSON.stringify({ inspector_id, ppms }),
    }),
  inspect: () =>
    request<Schemas["TriggerOut"]>("/api/production/trigger", {
      method: "POST",
    }),
  promptDone: (result_id: number) =>
    request<Production>("/api/production/prompt-done", {
      method: "POST",
      body: JSON.stringify({ result_id }),
    }),
  adjustCounters: (ok_delta: number, ng_delta: number) =>
    request<Counters>("/api/production/counters", {
      method: "POST",
      body: JSON.stringify({ action: "adjust", ok_delta, ng_delta }),
    }),
  resetLot: () =>
    request<Counters>("/api/production/counters", {
      method: "POST",
      body: JSON.stringify({ action: "reset" }),
    }),
  results: (q: ResultQuery = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(q))
      if (v !== undefined && v !== "") p.set(k, String(v));
    return request<ResultRow[]>(`/api/results?${p.toString()}`);
  },
  result: (id: number) => request<ResultDetail>(`/api/results/${id}`),
  reasons: () =>
    request<Record<string, { ja?: string | null; en?: string | null }>>(
      "/api/reasons",
    ),
};

/** Filters of the 検査結果 page (list and CSV). */
export interface ResultQuery {
  limit?: number;
  recipe_id?: string;
  day?: string;
  status?: string;
  day_from?: string;
  day_to?: string;
  q?: string;
  before_id?: number;
}

/** The filtered results as a CSV file (UTF-8 with BOM, opens in Excel). */
export const resultsCsvUrl = (q: ResultQuery, lang: string) => {
  const p = new URLSearchParams({ lang });
  for (const [k, v] of Object.entries(q))
    if (v !== undefined && v !== "" && k !== "limit" && k !== "before_id")
      p.set(k, String(v));
  return `/api/results.csv?${p.toString()}`;
};

/** The last result image (annotated); ``key`` busts the browser cache per result. */
export const lastResultUrl = (key: number | string) =>
  `/api/production/last.jpg?k=${key}`;
export const resultImageUrl = (id: number, kind: "nama" | "kekka") =>
  `/api/results/${id}/${kind}.jpg`;
/** An image of the data acquisition folder; ``folder`` only keeps the browser cache apart per folder. */
export const acquisitionImageUrl = (name: string, folder: string, w = 320) =>
  `/api/acquisition/image/${encodeURIComponent(name)}?w=${w}&f=${encodeURIComponent(folder)}`;
export const soundUrl = (name: string) =>
  `/api/sounds/${encodeURIComponent(name)}`;

const enc = encodeURIComponent;
/** A recipe id keeps its variant slash ("828387YA6A/RH"); each piece is encoded. */
const partPath = (id: string) => id.split("/").map(enc).join("/");

/** Picture of a part on the selection screen (``v`` = version, so a new picture is not cached). */
export const partPictureUrl = (id: string, version: string) =>
  `/api/parts/${partPath(id)}/thumbnail?v=${enc(version)}`;

export interface ExportQuery {
  parts: string[];
  models: boolean;
  settings: boolean;
}
const exportQuery = (q: ExportQuery) =>
  [
    ...q.parts.map((p) => `parts=${enc(p)}`),
    `models=${q.models}`,
    `settings=${q.settings}`,
  ].join("&");
/** Download link of a part package (the browser saves the .zip). */
export const exportPackageUrl = (q: ExportQuery) =>
  `/api/transfer/export?${exportQuery(q)}`;

/** The part image cut from the live merged canvas, or from a saved one (``sample``, file name). */
/** The part image cut from the canvas; ``window`` = only that step's window (e.g. a 日常点検 position). */
export const partImageUrl = (
  id: string,
  maxWidth = 4096,
  sample?: string | null,
  window?: string | null,
) =>
  `/api/parts/${partPath(id)}/image.jpg?max_width=${maxWidth}${sample ? `&sample=${enc(sample)}` : ""}${window ? `&window=${enc(window)}` : ""}&t=${Date.now()}`;

export interface CanvasRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export const mergeSnapshotUrl = (
  profile: string,
  scale?: number,
  crop?: CanvasRect,
  opts?: {
    part?: string | null;
    draft?: AdjustDraft | null;
    sample?: string | null;
  },
) => {
  const q = new URLSearchParams();
  if (scale) q.set("scale", String(scale));
  if (crop)
    for (const [k, v] of Object.entries(crop)) q.set(k, String(Math.round(v)));
  if (opts?.part) q.set("part", opts.part);
  if (opts?.draft) q.set("draft", JSON.stringify(opts.draft));
  if (opts?.sample) q.set("sample", opts.sample);
  q.set("t", String(Date.now()));
  return `/api/merge/${enc(profile)}/snapshot.jpg?${q.toString()}`;
};

/** ws:// URL for a backend WebSocket path, relative to the page (works behind the Vite proxy too). */
export function wsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

/** One saved view of the current lens calibration (0-based). */
export const lensViewUrl = (
  cameraId: string,
  index: number,
  recordId: string,
  maxWidth = 1280,
) =>
  `/api/calibration/cameras/${enc(cameraId)}/intrinsics/views/${index}.jpg?max_width=${maxWidth}&r=${enc(recordId)}`;

export const snapshotUrl = (cameraId: string, maxWidth?: number) =>
  `/api/cameras/${encodeURIComponent(cameraId)}/snapshot.jpg${maxWidth ? `?max_width=${maxWidth}` : ""}`;

// -- 画像を書き出す: the saved pictures of a part's inspections as one .zip ----------------------
export type ImageExportContents = Schemas["ImageExportOut"];
export interface ImageExportQuery {
  recipe_id: string;
  variants: boolean;
  day_from?: string;
  day_to?: string;
  ok: boolean;
  ng: boolean;
  recheck: boolean;
  raw: boolean;
  result: boolean;
}
const imageExportQuery = (q: ImageExportQuery) =>
  Object.entries(q)
    .filter(([, v]) => v !== undefined && v !== "")
    .map(([k, v]) => `${k}=${enc(String(v))}`)
    .join("&");
export const imageExport = {
  /** What the .zip would contain (nothing is downloaded). */
  contents: (q: ImageExportQuery) => request<ImageExportContents>(`/api/image-export?${imageExportQuery(q)}`),
  /** Download link; ``lang`` = language of the NG reasons in results.csv. */
  url: (q: ImageExportQuery, lang: string) => `/api/image-export.zip?${imageExportQuery(q)}&lang=${lang}`,
};
