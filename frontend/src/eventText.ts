// The events of the dashboard in plain words. null = only for the program itself (not listed there);
// undefined = unknown type (listed as it is). The I/O page shows the raw events.
import type { TFunction } from "i18next";
import { localText, type Lang } from "@/i18n";
import type { AikensaEvent } from "@/api/client";

export interface EventLine {
  text: string;
  color?: string;
}

/** "828447UA0A/end-keypoint@current" -> "828447UA0A / end-keypoint" */
export const slotName = (alias: string) => (alias.split("@")[0] ?? alias).replace("/", " / ");

const HIDDEN =
  /^(production\.(state|counters|settings|prompt_done)|inspection\.trigger|io\.(input|outputs)|local_ai\.job|calibration\.view|acquisition\.(trigger|armed)|assistant\.|system\.|station\.(stopped|renamed)|agc\.(lot|busy|idle|counters|settings|warmed))/;

export function eventLine(
  e: AikensaEvent,
  t: TFunction,
  lang: Lang,
  part: (id: string) => string,
): EventLine | null | undefined {
  const d = e.data as Record<string, unknown>;
  const s = (k: string) => (d[k] == null ? "" : String(d[k]));
  if (HIDDEN.test(e.type)) return null;
  switch (e.type) {
    case "station.started":
      return { text: t("events.started") };
    case "station.cameras":
      return { text: t("events.cameras") };
    case "camera.state": {
      const bad = s("state") === "error" || s("state") === "unsupported";
      const state = t(`state.${s("state")}`, { defaultValue: s("state") });
      return {
        text: `${s("camera_id").toUpperCase()}: ${state}${s("error") && ` (${s("error")})`}`,
        color: bad ? "red" : undefined,
      };
    }
    case "io.connection":
      return {
        text: `I/O (PLC): ${t(d.connected ? "state.connected" : "state.disconnected")}`,
        color: d.connected ? undefined : "red",
      };
    case "inspection.result": {
      const why = localText(d.message as Parameters<typeof localText>[0], lang) ?? s("reason");
      const color = { OK: "green", NG: "red" }[s("status")] ?? "orange";
      return { text: `${part(s("recipe_id"))}: ${s("status")}${why && s("status") !== "OK" ? ` (${why})` : ""}`, color };
    }
    case "agc.result": {
      const r = d.result as { ok?: number; ng?: number } | undefined;
      const ng = r?.ng ?? 0;
      const phase = t(`agc.phase_${s("phase")}`);
      return { text: t("agc.evResult", { part: part(s("part")), phase, ok: r?.ok ?? 0, ng }).trim(), color: ng ? "red" : "green" };
    }
    case "agc.part":
      return d.part ? { text: t("agc.evPart", { part: part(s("part")) }) } : null;
    case "agc.plc":
      return { text: t(d.connected ? "agc.evPlcOn" : "agc.evPlcOff"), color: d.connected ? undefined : "red" };
    case "agc.shutdown":
      return { text: t(d.allowed ? "agc.evShutdown" : "agc.evShutdownOff"), color: "orange" };
    case "agc.error":
      return { text: t("events.error", { message: s("message") }), color: "red" };
    case "production.warmed":
      return { text: t("events.warmed", { part: part(s("part")) }) };
    case "production.rejected":
      return { text: t(`events.rejected.${s("reason")}`, { defaultValue: t("events.rejected.other") }), color: "orange" };
    case "production.error":
    case "acquisition.error":
      return { text: t("events.error", { message: s("message") }), color: "red" };
    case "acquisition.captured":
      return { text: t("events.captured") };
    case "parts.changed":
      return { text: t("events.parts") };
    case "calibration.saved":
      return { text: t("events.calibration") };
    case "daily_check.expired":
      return { text: t("events.dailyExpired"), color: "orange" };
    case "daily_check.rule":
      return { text: t(d.required ? "events.dailyRuleOn" : "events.dailyRuleOff", { hours: s("hours") }) };
    case "images.cleanup":
      return { text: t("events.cleanup", { n: s("deleted_files") }) };
    case "local_ai.state":
      if (s("state") === "ready") return { text: t("events.aiReady") };
      if (s("state") === "error") return { text: t("events.aiError"), color: "orange" };
      return null;
    case "models.sam":
      if (s("state") === "done") return { text: t("events.samDone") };
      if (s("state") === "error") return { text: t("events.samError"), color: "orange" };
      return null;
    case "parts.updates": {
      const n = ((d.waiting as string[] | undefined) ?? []).length;
      return n ? { text: t("events.partsWaiting", { n }) } : null;
    }
    case "models.updates": {
      const list = ((d.done as string[] | undefined) ?? []).map(slotName).join(", ");
      if (s("state") === "error") return { text: t("events.updateError"), color: "orange" };
      if (s("state") !== "done") return null;
      if (s("kind") === "publish") return { text: t("events.published", { list }), color: "green" };
      return list ? { text: t("events.updated", { list }), color: "green" } : { text: t("events.checked") };
    }
    default:
      return undefined;
  }
}
