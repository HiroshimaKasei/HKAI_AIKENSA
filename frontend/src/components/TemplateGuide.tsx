// Placement guide for the template (homography) board: the board on the merged canvas, where each camera should
// see it (station reference, e.g. the legacy layout) and where it sees it now (saved homography), plus the
// corners found by "board detection" plotted on the board. BoardOutlineOverlay draws the expected board
// outline on a camera's live image, so the operator can line the real board up with it.
import { Badge, Card, Group, List, SegmentedControl, Stack, Text, Title } from "@mantine/core";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { CalibrationLayout, Detection } from "@/api/client";
import { ImageOverlay } from "@/components/ImageOverlay";

type Pt = [number, number];
export const CAMERA_COLORS = ["#228be6", "#fd7e14", "#40c057", "#be4bdb"];
const poly = (pts: readonly (readonly number[])[]) => pts.map(([x, y]) => `${x},${y}`).join(" ");

export function TemplateGuideCard({
  layout,
  detections,
}: {
  layout: CalibrationLayout;
  detections: Record<string, Detection | null>;
}) {
  const { t } = useTranslation();
  const [show, setShow] = useState<"both" | "reference" | "current">("both");
  const { width: cw = 1, height: ch = 1 } = layout.canvas;
  const [bx, by, bw, bh] = layout.board.rect;
  const [cols, rows] = layout.board.squares;
  const sq = layout.board.square_px;
  const sw = cw / 500;
  const hasCurrent = layout.cameras.some((c) => c.current);

  const squares = [];
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++)
      if ((r + c) % 2 === 0)
        squares.push(<rect key={`${r}-${c}`} x={bx + c * sq} y={by + r * sq} width={sq} height={sq} fill="#3b3f45" />);
  const ticks = [];
  for (let c = 1; c <= cols; c++)
    if (c === 1 || c % 5 === 0)
      ticks.push(
        <text key={`c${c}`} x={bx + (c - 0.5) * sq} y={by - sq * 0.25} fill="#adb5bd" fontSize={sq * 0.55} textAnchor="middle">
          {c}
        </text>,
      );
  for (let r = 1; r <= rows; r++)
    if (r === 1 || r % 5 === 0)
      ticks.push(
        <text key={`r${r}`} x={bx - sq * 0.3} y={by + (r - 0.35) * sq} fill="#adb5bd" fontSize={sq * 0.55} textAnchor="end">
          {r}
        </text>,
      );

  // detected ChArUco corners -> board position (corner k: row k / (cols-1), column k % (cols-1))
  const dots = layout.cameras.flatMap((c, i) =>
    (detections[c.camera_id]?.ids ?? []).map((id) => {
      const col = (id % (cols - 1)) + 1;
      const row = Math.floor(id / (cols - 1)) + 1;
      return <circle key={`${c.camera_id}-${id}`} cx={bx + col * sq} cy={by + row * sq} r={sq * 0.16} fill={CAMERA_COLORS[i % 4]} />;
    }),
  );

  const range = (v: CalibrationLayout["cameras"][number]["reference_visible"]) =>
    v ? t("calib.guideRange", { c0: v.col_from, c1: v.col_to, r0: v.row_from, r1: v.row_to }) : t("calib.guideNone");

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start">
          <div>
            <Title order={4}>{t("calib.guideTitle")}</Title>
            <Text size="sm" c="dimmed">
              {t(layout.reference_source === "station" ? "calib.guideRefStation" : "calib.guideRefDefault")}
            </Text>
          </div>
          {hasCurrent && (
            <SegmentedControl
              size="xs"
              value={show}
              onChange={(v) => setShow(v as typeof show)}
              data={[
                { value: "both", label: t("calib.guideBoth") },
                { value: "reference", label: t("calib.guideReference") },
                { value: "current", label: t("calib.guideCurrent") },
              ]}
            />
          )}
        </Group>
        <svg viewBox={`${-sq} ${-sq} ${cw + 2 * sq} ${ch + 2 * sq}`} style={{ width: "100%", background: "#1a1b1e", borderRadius: 6 }}>
          <rect x={0} y={0} width={cw} height={ch} fill="none" stroke="#5c5f66" strokeWidth={sw} strokeDasharray={`${sw * 4} ${sw * 4}`} />
          <rect x={bx} y={by} width={bw} height={bh} fill="#e9ecef" />
          {squares}
          {ticks}
          {layout.cameras.map((c, i) => {
            const col = CAMERA_COLORS[i % 4];
            return (
              <g key={c.camera_id}>
                {show !== "current" && c.reference && (
                  <polygon points={poly(c.reference)} fill={`${col}22`} stroke={col} strokeWidth={sw * 2} strokeDasharray={`${sw * 6} ${sw * 4}`} />
                )}
                {show !== "reference" && c.current && <polygon points={poly(c.current)} fill="none" stroke={col} strokeWidth={sw * 3} />}
                {(c.reference ?? c.current) && (
                  <text
                    x={(c.reference ?? c.current)![0]![0] + sw * 8}
                    y={(c.reference ?? c.current)![0]![1] + sq * 1.1}
                    fill={col}
                    fontSize={sq * 0.9}
                    fontWeight={700}
                    stroke="#000"
                    strokeWidth={sw}
                    paintOrder="stroke"
                  >
                    {c.camera_id}
                  </text>
                )}
              </g>
            );
          })}
          {dots}
        </svg>
        <Group gap="lg" align="flex-start">
          {layout.cameras.map((c, i) => (
            <Stack key={c.camera_id} gap={2}>
              <Text fw={700} c={CAMERA_COLORS[i % 4]}>
                {c.camera_id}
              </Text>
              <Text size="sm">
                {t("calib.guideShould")}: {range(c.reference_visible)}
              </Text>
              {c.current && (
                <Text size="sm">
                  {t("calib.guideNow")}: {range(c.current_visible)}
                </Text>
              )}
              {detections[c.camera_id] && (
                <Text size="sm" c="dimmed">
                  {t("calib.guideDetected", { n: detections[c.camera_id]!.corners })}
                </Text>
              )}
            </Stack>
          ))}
          {layout.overlaps.map((o) => (
            <Badge key={o.cameras.join("-")} variant="light" size="lg" color="grape">
              {t("calib.guideOverlap", {
                a: o.cameras[0],
                b: o.cameras[1],
                sq: o.squares.toFixed(1),
                mm: o.mm != null ? ` ≈ ${o.mm.toFixed(0)} mm` : "",
              })}
            </Badge>
          ))}
        </Group>
        <List size="sm" spacing={2}>
          <List.Item>{t("calib.guideStep1")}</List.Item>
          <List.Item>{t("calib.guideStep2")}</List.Item>
          <List.Item>{t("calib.guideStep3")}</List.Item>
          <List.Item>{t("calib.guideStep4")}</List.Item>
        </List>
      </Stack>
    </Card>
  );
}

/** Expected (dashed, reference) and current (solid) board outline on a camera image of the given size. */
export function BoardOutlineOverlay({
  camera,
  color,
}: {
  camera: CalibrationLayout["cameras"][number];
  color: string;
}) {
  const [w, h] = camera.image_size;
  const sw = Math.max(w, h) / 350;
  return (
    <ImageOverlay width={w} height={h}>
      {camera.reference_board && (
        <polygon points={poly(camera.reference_board as Pt[])} fill="none" stroke="#fab005" strokeWidth={sw} strokeDasharray={`${sw * 5} ${sw * 3}`} />
      )}
      {camera.current_board && <polygon points={poly(camera.current_board as Pt[])} fill="none" stroke={color} strokeWidth={sw * 0.8} />}
    </ImageOverlay>
  );
}
