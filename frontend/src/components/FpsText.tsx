// Capture frame rate of a camera: measured fps (frames the camera really delivered) and the configured limit.
import { Text } from "@mantine/core";
import { useTranslation } from "react-i18next";

export function FpsText({ fps, maxFps, size = "sm" }: { fps: number; maxFps?: number; size?: string }) {
  const { t } = useTranslation();
  const low = maxFps != null && maxFps > 0 && fps > 0 && fps < maxFps * 0.8;
  return (
    <Text size={size} c={fps === 0 ? "dimmed" : low ? "orange" : undefined}>
      {t("camera.captureFps", { fps: fps.toFixed(1) })}
      {maxFps ? ` ${t("camera.fpsLimit", { max: maxFps })}` : ""}
    </Text>
  );
}
