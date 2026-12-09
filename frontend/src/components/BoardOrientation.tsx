// The detected calibration board drawn over the camera image (its squares, the origin square = column 1 /
// row 1, arrows for increasing columns and rows, column / row numbers), so the calibrator sees how the board
// lies and which way round it is. Uses the board -> image homography the detect API fits to the corners.
import { Alert, Text } from "@mantine/core";
import { IconAlertTriangle, IconCheck } from "@tabler/icons-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { CalibrationLayout, Detection } from "@/api/client";
import { ImageOverlay } from "@/components/ImageOverlay";

type Pt = [number, number];
const COL_COLOR = "#fa5252";
const ROW_COLOR = "#40c057";

/** Board point (column, row in squares; (0, 0) = outer corner before column 1 / row 1) -> image pixels. */
function project(h: number[][], c: number, r: number): Pt | null {
  const [a, b, d] = [h[0]!, h[1]!, h[2]!];
  const w = d[0]! * c + d[1]! * r + d[2]!;
  if (w <= 1e-9) return null; // behind the camera: far outside the image
  return [(a[0]! * c + a[1]! * r + a[2]!) / w, (b[0]! * c + b[1]! * r + b[2]!) / w];
}

const line = (h: number[][], c0: number, r0: number, c1: number, r1: number) => {
  const p = project(h, c0, r0);
  const q = project(h, c1, r1);
  return p && q ? { x1: p[0], y1: p[1], x2: q[0], y2: q[1] } : null;
};

/** Columns / rows of the board the detected corners cover (1-based squares). */
export function detectedRange(det: Detection) {
  const n = det.board_squares[0] - 1;
  if (!det.ids.length || n <= 0) return null;
  const cols = det.ids.map((id) => (id % n) + 1);
  const rows = det.ids.map((id) => Math.floor(id / n) + 1);
  return { c0: Math.min(...cols), c1: Math.max(...cols) + 1, r0: Math.min(...rows), r1: Math.max(...rows) + 1 };
}

/** True when the board lies turned against the expected outline (TL, TR, BR, BL in camera pixels):
 * its columns run the other way. null = cannot tell. */
export function boardTurned(det: Detection, expected: Pt[] | null | undefined): boolean | null {
  const h = det.board_to_image;
  if (!h || !expected || expected.length !== 4) return null;
  const [cols, rows] = det.board_squares;
  const a = project(h, 0, rows / 2);
  const b = project(h, cols, rows / 2);
  if (!a || !b) return null;
  const [tl, tr] = [expected[0]!, expected[1]!];
  const dot = (b[0] - a[0]) * (tr[0] - tl[0]) + (b[1] - a[1]) * (tr[1] - tl[1]);
  return dot < 0;
}

export function DetectedBoardOverlay({ det, color = "#ffffff" }: { det: Detection; color?: string }) {
  const { t } = useTranslation();
  const h = det.board_to_image;
  if (!h) return null;
  const [cols, rows] = det.board_squares;
  const o = project(h, 0, 0);
  const one = project(h, 1, 0);
  const sqPx = o && one ? Math.hypot(one[0] - o[0], one[1] - o[1]) : Math.max(det.image_width, det.image_height) / 40;
  const sw = Math.max(1.5, sqPx / 18);
  const fs = Math.max(14, sqPx * 0.7);

  const grid: ReactNode[] = [];
  for (let c = 0; c <= cols; c++) {
    const l = line(h, c, 0, c, rows);
    if (l) grid.push(<line key={`c${c}`} {...l} stroke={color} strokeOpacity={c === 0 || c === cols ? 0.95 : 0.35} strokeWidth={c === 0 || c === cols ? sw * 2 : sw} />);
  }
  for (let r = 0; r <= rows; r++) {
    const l = line(h, 0, r, cols, r);
    if (l) grid.push(<line key={`r${r}`} {...l} stroke={color} strokeOpacity={r === 0 || r === rows ? 0.95 : 0.35} strokeWidth={r === 0 || r === rows ? sw * 2 : sw} />);
  }
  const origin = [project(h, 0, 0), project(h, 1, 0), project(h, 1, 1), project(h, 0, 1)];
  const labels: ReactNode[] = [];
  const label = (key: string, p: Pt | null, text: string, fill: string) =>
    p &&
    labels.push(
      <text key={key} x={p[0]} y={p[1]} fill={fill} fontSize={fs} fontWeight={700} textAnchor="middle" dominantBaseline="middle" stroke="#000" strokeWidth={fs / 7} paintOrder="stroke">
        {text}
      </text>,
    );
  // numbers just outside the board edge; inside it (second row / column) when that spot is off the image
  const seen = (q: Pt | null) => !!q && q[0] >= fs && q[1] >= fs && q[0] <= det.image_width - fs && q[1] <= det.image_height - fs;
  const place = (out: Pt | null, inner: Pt | null) => (seen(out) ? out : inner);
  for (let c = 1; c <= cols; c++)
    if (c === 1 || c % 5 === 0) label(`lc${c}`, place(project(h, c - 0.5, -0.7), project(h, c - 0.5, 1.5)), String(c), COL_COLOR);
  for (let r = 1; r <= rows; r++)
    if (r === 1 || r % 5 === 0) label(`lr${r}`, place(project(h, -0.8, r - 0.5), project(h, 1.5, r - 0.5)), String(r), ROW_COLOR);
  // arrows from the origin square along the first row / column: always on the board, so always in view
  const colArrow = line(h, 0.5, 0.5, Math.min(5, cols) - 0.5, 0.5);
  const rowArrow = line(h, 0.5, 0.5, 0.5, Math.min(5, rows) - 0.5);
  label("ac", project(h, Math.min(5, cols) + 0.6, 0.5), t("calib.axisCol"), COL_COLOR);
  label("ar", project(h, 0.5, Math.min(5, rows) + 0.5), t("calib.axisRow"), ROW_COLOR);
  label("o", project(h, 0.5, 0.5), "①", "#fff");

  return (
    <ImageOverlay width={det.image_width} height={det.image_height}>
      <defs>
        {[COL_COLOR, ROW_COLOR].map((c) => (
          <marker key={c} id={`arrow-${c.slice(1)}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill={c} />
          </marker>
        ))}
      </defs>
      {grid}
      {origin.every(Boolean) && <polygon points={origin.map((p) => p!.join(",")).join(" ")} fill="#fa5252" fillOpacity={0.55} stroke="#fa5252" strokeWidth={sw * 2} />}
      {colArrow && <line {...colArrow} stroke={COL_COLOR} strokeWidth={sw * 4} markerEnd={`url(#arrow-${COL_COLOR.slice(1)})`} />}
      {rowArrow && <line {...rowArrow} stroke={ROW_COLOR} strokeWidth={sw * 4} markerEnd={`url(#arrow-${ROW_COLOR.slice(1)})`} />}
      {labels}
    </ImageOverlay>
  );
}

/** Under a camera on the homography tab: is the board the right way round, and which part of it is seen. */
export function OrientationNotice({ det, camera }: { det: Detection | null; camera: CalibrationLayout["cameras"][number] | undefined }) {
  const { t } = useTranslation();
  if (!det || !det.board_to_image) return null;
  const turned = boardTurned(det, camera?.reference_board as Pt[] | null | undefined);
  const seen = detectedRange(det);
  const v = camera?.reference_visible;
  const sees = seen ? t("calib.orientSees", { c0: seen.c0, c1: seen.c1, r0: seen.r0, r1: seen.r1 }) : "";
  const should = v ? t("calib.orientShould", { c0: v.col_from, c1: v.col_to }) : "";
  if (turned) {
    return (
      <Alert color="red" icon={<IconAlertTriangle size={18} />} title={t("calib.orientTurnedTitle")} mt="xs">
        <Text size="sm">{t("calib.orientTurned")}</Text>
        <Text size="sm">
          {sees} {should}
        </Text>
      </Alert>
    );
  }
  return (
    <Alert color={turned === false ? "green" : "gray"} icon={<IconCheck size={18} />} mt="xs" py={6}>
      <Text size="sm">
        {turned === false ? t("calib.orientOk") : t("calib.orientUnknown")} {sees} {should}
      </Text>
    </Alert>
  );
}
