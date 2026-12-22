// カメラ補正 from 検査: the same 手動補正 panel as キャリブレーション → 3. 合成画像・切り出し (MergeAdjustPanel), opened
// for the part being inspected: its calibration profile, the preview over its crop, "品番毎" pre-selected. Saves
// exactly what the calibration page saves (data/calibration/<station>/); nothing else changes.
import { Alert, Loader, Modal, Stack } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CanvasRect } from "@/api/client";
import { setOf } from "@/cameraSets";
import { MergeAdjustPanel } from "@/components/MergeAdjustPanel";

interface Props {
  opened: boolean;
  onClose: () => void;
  /** Recipe id of the part being inspected. */
  part: string;
  profile: string;
}

export function CameraAdjustModal({ opened, onClose, part, profile }: Props) {
  const { t } = useTranslation();
  return (
    <Modal opened={opened} onClose={onClose} size="90%" title={t("prod.cameraAdjustTitle")}>
      {opened && <Body part={part} profile={profile} />}
    </Modal>
  );
}

function Body({ part, profile }: { part: string; profile: string }) {
  const { t } = useTranslation();
  const status = useQuery({ queryKey: ["calibration"], queryFn: api.calibration });
  const geo = useQuery({ queryKey: ["part-geometry", part], queryFn: () => api.partGeometry(part) });
  const [chosen, setChosen] = useState<string | null>(part);
  if (status.error || geo.error) {
    return (
      <Alert color="red" icon={<IconAlertTriangle size={18} />}>
        {(status.error ?? geo.error)?.message}
      </Alert>
    );
  }
  if (!status.data || !geo.data) return <Loader />;
  const crop = cropOf(geo.data.outline, geo.data.image_rect, setOf(status.data, profile).canvas ?? status.data.canvas);
  return (
    <Stack>
      <Alert color="blue" variant="light" py={6}>
        {t("prod.cameraAdjustHelp")}
      </Alert>
      <MergeAdjustPanel status={status.data} profile={profile} crop={crop} part={chosen} onPartChange={setChosen} />
    </Stack>
  );
}

/** The part's crop on the canvas (the corners actually cut, else the rectangle), else the middle band. */
function cropOf(
  outline: [number, number][] | null | undefined,
  rect: [number, number, number, number] | null | undefined,
  canvas: { width: number; height: number },
): CanvasRect {
  if (outline && outline.length) {
    const xs = outline.map((p) => p[0]);
    const ys = outline.map((p) => p[1]);
    const x = Math.max(0, Math.floor(Math.min(...xs)));
    const y = Math.max(0, Math.floor(Math.min(...ys)));
    return { x, y, w: Math.ceil(Math.max(...xs)) - x, h: Math.ceil(Math.max(...ys)) - y };
  }
  if (rect) return { x: rect[0], y: rect[1], w: rect[2], h: rect[3] };
  return { x: 0, y: Math.round(canvas.height * 0.45), w: canvas.width, h: Math.round(canvas.height * 0.12) };
}
