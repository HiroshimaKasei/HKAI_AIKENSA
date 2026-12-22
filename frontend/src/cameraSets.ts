// Camera sets (カメラ構成): a group of cameras merged on its own canvas with its own homographies. A set is the
// calibration profile of the same name; "default" is the main one.
import type { TFunction } from "i18next";
import type { CalibrationStatus } from "@/api/client";

/** One colour per camera of a set (up to 8), in the order of the set. */
export const CAMERA_COLORS = ["#228be6", "#fd7e14", "#40c057", "#be4bdb", "#fab005", "#15aabf", "#f06595", "#868e96"];
export const cameraColor = (i: number) => CAMERA_COLORS[i % CAMERA_COLORS.length]!;

export const setLabel = (t: TFunction, s: { name: string; label?: string | null }) =>
  s.label || (s.name === "default" ? t("camSet.main") : s.name);

export const setOptions = (t: TFunction, status: CalibrationStatus) =>
  status.profiles.map((p) => ({ value: p.name, label: setLabel(t, p) }));

/** Cameras and canvas of a set (an unknown name: the main canvas without cameras). */
export function setOf(status: CalibrationStatus | undefined, name: string) {
  const p = status?.profiles.find((x) => x.name === name);
  return { cameras: p?.cameras.map((c) => c.camera_id) ?? [], canvas: p?.canvas ?? status?.canvas };
}
