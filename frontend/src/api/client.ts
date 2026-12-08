// Thin typed wrapper over the backend REST API.
// Types come from src/api/schema.d.ts, generated from the backend OpenAPI schema (`npm run gen:api`).
import type { components } from "./schema";

export type Schemas = components["schemas"];
export type Status = Schemas["StatusOut"];
export type CameraStatus = Schemas["CameraStatusOut"];
export type IoStatus = Schemas["IoStatusOut"];
export type SystemInfo = Schemas["SystemInfo"];
export type AikensaEvent = Schemas["EventOut"];
export type Discover = Schemas["DiscoverOut"];
export type CalibrationStatus = Schemas["CalibrationStatusOut"];
export type Detection = Schemas["DetectionOut"];
export type Views = Schemas["ViewsOut"];
export type AddView = Schemas["AddViewOut"];
export type IntrinsicsSolve = Schemas["IntrinsicsSolveOut"];
export type HomographyResult = Schemas["HomographyOut"];
export type MergeInfo = Schemas["MergeInfoOut"];
export type MergeCapture = Schemas["MergeCaptureOut"];
export type MergeAdjust = Schemas["MergeAdjust"];
export type MergeAdjustInfo = Schemas["MergeAdjustOut"];
export type RecipeInfo = Schemas["RecipeInfoOut"];
export type CameraSettings = Schemas["CameraSettingsOut"];
export type CameraAssign = Schemas["CameraAssignIn"];
export type ModelAlias = Schemas["ModelAliasOut"];
export type ModelDetail = Schemas["ModelDetailOut"];
export type ModelInfo = Schemas["ModelInfoOut"];
export type PartModels = Schemas["PartModelsOut"];
export type PartRegions = Schemas["PartRegionsOut"];
export type Rect4 = [number, number, number, number];
export type CameraControlsInfo = Schemas["CameraControlsOut"];
export type CameraControl = Schemas["CameraControlOut"];
export type CameraControlsIn = Schemas["CameraControlsIn"];
export type AssignIn = Schemas["AssignIn"];
export type AssignOut = Schemas["AssignOut"];
export type AliasDetail = Schemas["AliasDetailOut"];
export type Production = Schemas["ProductionStatusOut"];
export type LastResult = Schemas["LastResultOut"];
export type Counters = Schemas["CountersOut"];
export type ResultRow = Schemas["ResultRowOut"];
export type ResultDetail = Schemas["ResultDetailOut"];
export type IoTiming = Schemas["IoTimingOut"];
export type IoTimingIn = Schemas["IoTimingIn"];
export type MySqlSettings = Schemas["MySqlSettingsOut"];
export type MySqlSettingsIn = Schemas["MySqlSettingsIn"];
export type MySqlCheck = Schemas["MySqlCheckOut"];
export type PartOperator = Schemas["PartOperatorOut"];
export type PartOperatorIn = Schemas["PartOperatorIn"];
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
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  status: () => request<Status>("/api/status"),
  systemInfo: () => request<SystemInfo>("/api/system/info"),
  station: () => request<Record<string, unknown>>("/api/station"),
  discoverCameras: () => request<Discover>("/api/cameras/discover"),
  trigger: () => request<{ count: number }>("/api/trigger", { method: "POST" }),
  setSimInput: (bit: number, value: boolean) =>
    request<void>(`/api/io/sim/inputs/${bit}`, { method: "POST", body: JSON.stringify({ value }) }),
  pulseSimInput: (bit: number, pulse_ms = 200) =>
    request<void>(`/api/io/sim/inputs/${bit}`, { method: "POST", body: JSON.stringify({ pulse_ms }) }),

  // calibration
  calibration: () => request<CalibrationStatus>("/api/calibration"),
  calibrationRefresh: () => request<string[]>("/api/calibration/refresh", { method: "POST" }),
  detect: (cam: string, board: BoardKind) =>
    request<Detection>(`/api/calibration/cameras/${enc(cam)}/detect?board=${board}`, { method: "POST" }),
  views: (cam: string) => request<Views>(`/api/calibration/cameras/${enc(cam)}/views`),
  addView: (cam: string) => request<AddView>(`/api/calibration/cameras/${enc(cam)}/views`, { method: "POST" }),
  clearViews: (cam: string) => request<Views>(`/api/calibration/cameras/${enc(cam)}/views`, { method: "DELETE" }),
  removeView: (cam: string, index: number) =>
    request<Views>(`/api/calibration/cameras/${enc(cam)}/views/${index}`, { method: "DELETE" }),
  solveIntrinsics: (cam: string, save: boolean) =>
    request<IntrinsicsSolve>(`/api/calibration/cameras/${enc(cam)}/intrinsics?save=${save}`, { method: "POST" }),
  homography: (profile: string, cam: string, save: boolean) =>
    request<HomographyResult>(
      `/api/calibration/profiles/${enc(profile)}/cameras/${enc(cam)}/homography?save=${save}`,
      { method: "POST" },
    ),
  mergeInfo: (profile: string, part?: string | null) =>
    request<MergeInfo>(`/api/merge/${enc(profile)}${part ? `?part=${enc(part)}` : ""}`),
  mergeAdjust: (profile: string, part?: string | null) =>
    request<MergeAdjustInfo>(`/api/merge/${enc(profile)}/adjust${part ? `?part=${enc(part)}` : ""}`),
  setMergeAdjust: (profile: string, cam: string, adjust: MergeAdjust, part?: string | null) =>
    request<MergeAdjustInfo>(
      `/api/merge/${enc(profile)}/adjust/${enc(cam)}${part ? `?part=${enc(part)}` : ""}`,
      { method: "PUT", body: JSON.stringify(adjust) },
    ),
  parts: () => request<RecipeInfo[]>("/api/parts"),
  // a recipe id has a variant part ("828387YA6A/RH"): keep the slash, encode the pieces
  partModels: (id: string) => request<PartModels>(`/api/parts/${partPath(id)}/models`),
  partRegions: (id: string) => request<PartRegions>(`/api/parts/${partPath(id)}/regions`),
  setPartRegion: (id: string, step: string, rect: Rect4 | null) =>
    request<PartRegions>(`/api/parts/${partPath(id)}/regions/${enc(step)}`, {
      method: "PUT",
      body: JSON.stringify({ rect }),
    }),
  models: () => request<ModelAlias[]>("/api/models"),
  modelDetail: (alias: string) => request<ModelDetail>(`/api/models/detail?alias=${enc(alias)}`),
  allCheckpoints: () => request<ModelDetail[]>("/api/models/all"),
  /** Upload a .pt checkpoint (raw body; the server stores it by SHA-256 and reads its classes). */
  importModel: (file: File) =>
    request<ModelDetail>(`/api/models/import?filename=${enc(file.name)}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
    }),
  assignModel: (body: AssignIn) =>
    request<AssignOut>("/api/models/assign", { method: "POST", body: JSON.stringify(body) }),
  aliasDetail: (alias: string) => request<AliasDetail>(`/api/models/alias?alias=${enc(alias)}`),

  // settings
  cameraSettings: () => request<CameraSettings>("/api/settings/cameras"),
  setCameraSettings: (body: CameraAssign) =>
    request<CameraSettings>("/api/settings/cameras", { method: "PUT", body: JSON.stringify(body) }),
  cameraControls: (cameraId: string) => request<CameraControlsInfo>(`/api/settings/cameras/${enc(cameraId)}/controls`),
  setCameraControls: (cameraId: string, body: CameraControlsIn) =>
    request<CameraControlsInfo>(`/api/settings/cameras/${enc(cameraId)}/controls`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  ioTiming: () => request<IoTiming>("/api/settings/io"),
  setIoTiming: (body: IoTimingIn) => request<IoTiming>("/api/settings/io", { method: "PUT", body: JSON.stringify(body) }),
  mysqlSettings: () => request<MySqlSettings>("/api/settings/mysql"),
  setMysqlSettings: (body: MySqlSettingsIn) =>
    request<MySqlSettings>("/api/settings/mysql", { method: "PUT", body: JSON.stringify(body) }),
  checkMysql: (body: Schemas["MySqlCheckIn"]) =>
    request<MySqlCheck>("/api/settings/mysql/check", { method: "POST", body: JSON.stringify(body) }),
  partOperator: (recipeId: string) => request<PartOperator>(`/api/parts/${partPath(recipeId)}/operator`),
  setPartOperator: (recipeId: string, body: PartOperatorIn) =>
    request<PartOperator>(`/api/parts/${partPath(recipeId)}/operator`, { method: "PUT", body: JSON.stringify(body) }),
  mergeCapture: (profile: string) => request<MergeCapture>(`/api/merge/${enc(profile)}/capture`, { method: "POST" }),

  // production (operator screen)
  production: () => request<Production>("/api/production"),
  productionParts: () => request<RecipeInfo[]>("/api/production/parts"),
  selectPart: (recipe_id: string | null) =>
    request<Production>("/api/production/part", { method: "PUT", body: JSON.stringify({ recipe_id }) }),
  setOperator: (inspector_id: string | null, ppms: string | null) =>
    request<Production>("/api/production/operator", { method: "PUT", body: JSON.stringify({ inspector_id, ppms }) }),
  inspect: () => request<Schemas["TriggerOut"]>("/api/production/trigger", { method: "POST" }),
  adjustCounters: (ok_delta: number, ng_delta: number) =>
    request<Counters>("/api/production/counters", {
      method: "POST",
      body: JSON.stringify({ action: "adjust", ok_delta, ng_delta }),
    }),
  resetLot: () =>
    request<Counters>("/api/production/counters", { method: "POST", body: JSON.stringify({ action: "reset" }) }),
  results: (q: { limit?: number; recipe_id?: string; day?: string; status?: string } = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== "") p.set(k, String(v));
    return request<ResultRow[]>(`/api/results?${p.toString()}`);
  },
  result: (id: number) => request<ResultDetail>(`/api/results/${id}`),
};

/** The last result image (annotated); ``key`` busts the browser cache per result. */
export const lastResultUrl = (key: number | string) => `/api/production/last.jpg?k=${key}`;
export const resultImageUrl = (id: number, kind: "nama" | "kekka") => `/api/results/${id}/${kind}.jpg`;
export const soundUrl = (name: string) => `/api/sounds/${encodeURIComponent(name)}`;

const enc = encodeURIComponent;
/** A recipe id keeps its variant slash ("828387YA6A/RH"); each piece is encoded. */
const partPath = (id: string) => id.split("/").map(enc).join("/");

/** The part image cut from the live merged canvas (coordinates = part-image px after scaling back). */
export const partImageUrl = (id: string, maxWidth = 4096) =>
  `/api/parts/${partPath(id)}/image.jpg?max_width=${maxWidth}&t=${Date.now()}`;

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
  opts?: { part?: string | null; draft?: AdjustDraft | null },
) => {
  const q = new URLSearchParams();
  if (scale) q.set("scale", String(scale));
  if (crop) for (const [k, v] of Object.entries(crop)) q.set(k, String(Math.round(v)));
  if (opts?.part) q.set("part", opts.part);
  if (opts?.draft) q.set("draft", JSON.stringify(opts.draft));
  q.set("t", String(Date.now()));
  return `/api/merge/${enc(profile)}/snapshot.jpg?${q.toString()}`;
};

/** ws:// URL for a backend WebSocket path, relative to the page (works behind the Vite proxy too). */
export function wsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

export const snapshotUrl = (cameraId: string, maxWidth?: number) =>
  `/api/cameras/${encodeURIComponent(cameraId)}/snapshot.jpg${maxWidth ? `?max_width=${maxWidth}` : ""}`;
