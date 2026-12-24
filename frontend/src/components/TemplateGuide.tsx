// Placement guide for the template (homography) board: the board on the merged canvas, where each camera should
// see it (station reference, e.g. the legacy layout) and where it sees it now (saved homography), plus the
// corners found by "board detection" plotted on the board. BoardOutlineOverlay draws the expected board
// outline on a camera's live image, so the operator can line the real board up with it.
import { Badge, Card, Group, List, SegmentedControl, Stack, Text, Title } from "@mantine/core";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { boardImageUrl, type CalibrationLayout, type Detection } from "@/api/client";
import { cameraColor } from "@/cameraSets";
import { ImageOverlay } from "@/components/ImageOverlay";

type Pt = [number, number];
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
  const [cols, rows] = layout.board.squares; // the whole board: corner numbers follow it
  const printed = layout.board.columns;
  const sq = layout.board.square_px;
  // lines and letters: by the squares, but still visible on the long canvas of a row of cameras
  const sw = Math.max(Math.min(cw / 500, sq / 12), cw / 1500);
  const fs = (squares: number) => Math.max(sq * squares, (cw * squares) / 100);
  const hasCurrent = layout.cameras.some((c) => c.current);

  const ticks = [];
  for (let c = 1; c <= printed; c++)
    if (c === 1 || c % 5 === 0)
      ticks.push(
        <text key={`c${c}`} x={bx + (c - 0.5) * sq} y={by - sq * 0.25} fill="#adb5bd" fontSize={fs(0.55)} textAnchor="middle">
          {c}
        </text>,
      );
  for (let r = 1; r <= rows; r++)
    if (r === 1 || r % 5 === 0)
      ticks.push(
        <text key={`r${r}`} x={bx - sq * 0.3} y={by + (r - 0.35) * sq} fill="#adb5bd" fontSize={fs(0.55)} textAnchor="end">
          {r}
        </text>,
      );

  // detected ChArUco corners -> board position (corner k: row k / (cols-1), column k % (cols-1))
  const dots = layout.cameras.flatMap((c, i) =>
    (detections[c.camera_id]?.ids ?? []).map((id) => {
      const col = (id % (cols - 1)) + 1;
      const row = Math.floor(id / (cols - 1)) + 1;
      return <circle key={`${c.camera_id}-${id}`} cx={bx + col * sq} cy={by + row * sq} r={sq * 0.16} fill={cameraColor(i)} />;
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
        <svg viewBox={`${-sq} ${-2.2 * sq} ${cw + 2 * sq} ${ch + 3.2 * sq}`} style={{ width: "100%", background: "#1a1b1e", borderRadius: 6 }}>
          <defs>
            {["fa5252", "40c057"].map((c) => (
              <marker key={c} id={`guide-arrow-${c}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="4" markerHeight="4" orient="auto">
                <path d="M0,0 L10,5 L0,10 z" fill={`#${c}`} />
              </marker>
            ))}
          </defs>
          <rect x={0} y={0} width={cw} height={ch} fill="none" stroke="#5c5f66" strokeWidth={sw} strokeDasharray={`${sw * 4} ${sw * 4}`} />
          {/* the board as printed: its markers show which way round it must lie */}
          <svg x={bx} y={by} width={bw} height={bh} viewBox={`0 0 ${printed} ${rows}`} preserveAspectRatio="none">
            <image href={boardImageUrl("template", 24, layout.profile)} width={cols} height={rows} preserveAspectRatio="none" />
          </svg>
          <rect x={bx} y={by} width={sq} height={sq} fill="#fa5252" fillOpacity={0.45} stroke="#fa5252" strokeWidth={sw * 3} />
          <text x={bx + sq * 1.3} y={by + sq * 0.75} fill="#fa5252" fontSize={fs(0.7)} fontWeight={700} stroke="#000" strokeWidth={sw} paintOrder="stroke">
            {t("calib.boardOrigin")}
          </text>
          <line x1={bx} y1={by - 1.4 * sq} x2={bx + 5 * sq} y2={by - 1.4 * sq} stroke="#fa5252" strokeWidth={sw * 4} markerEnd="url(#guide-arrow-fa5252)" />
          <text x={bx + 5.6 * sq} y={by - 1.15 * sq} fill="#fa5252" fontSize={fs(0.7)} fontWeight={700}>
            {t("calib.axisCol")}
          </text>
          <line x1={bx - 1.2 * sq} y1={by} x2={bx - 1.2 * sq} y2={by + 5 * sq} stroke="#40c057" strokeWidth={sw * 4} markerEnd="url(#guide-arrow-40c057)" />
          <text x={bx - 1.2 * sq} y={by + 6 * sq} fill="#40c057" fontSize={fs(0.7)} fontWeight={700} textAnchor="middle">
            {t("calib.axisRow")}
          </text>
          {ticks}
          {layout.cameras.map((c, i) => {
            const col = cameraColor(i);
            return (
              <g key={c.camera_id}>
                {show !== "current" && c.reference && (
                  <polygon points={poly(c.reference)} fill={`${col}22`} stroke={col} strokeWidth={sw * 2} strokeDasharray={`${sw * 6} ${sw * 4}`} />
                )}
                {show !== "reference" && c.current && <polygon points={poly(c.current)} fill="none" stroke={col} strokeWidth={sw * 3} />}
                {(c.reference ?? c.current) && (
                  <text
                    x={(c.reference ?? c.current)![0]![0] + sw * 8}
                    y={(c.reference ?? c.current)![0]![1] + fs(1.1)}
                    fill={col}
                    fontSize={fs(0.9)}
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
              <Text fw={700} c={cameraColor(i)}>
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
          <List.Item>{t("calib.guideStep0")}</List.Item>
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
