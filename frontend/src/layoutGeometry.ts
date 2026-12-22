// Where the parts of an inspection layout lie on the merged canvas: frames, and placing them in a column, a row or a
// grid. Canvas px; no imports at run time (tested by layoutGeometry.test.ts).
import type { InspectionLayout, LayoutPart, LayoutPosition } from "@/api/client";

export type Pt = [number, number];

/** The crop frame of a position on the canvas (TL, TR, BR, BL), turned by its rotation. */
export function frameOf(p: LayoutPosition, part: LayoutPart | undefined): Pt[] | null {
  if (!part) return null;
  const c = part.corners as Pt[];
  const dx = p.x - c[0]![0];
  const dy = p.y - c[0]![1];
  const q = c.map(([x, y]) => [x + dx, y + dy] as Pt);
  const cx = q.reduce((s, a) => s + a[0], 0) / 4;
  const cy = q.reduce((s, a) => s + a[1], 0) / 4;
  const a = ((p.rotation ?? 0) * Math.PI) / 180;
  return q.map(([x, y]) => [
    cx + (x - cx) * Math.cos(a) - (y - cy) * Math.sin(a),
    cy + (x - cx) * Math.sin(a) + (y - cy) * Math.cos(a),
  ]);
}

/** Smallest upright box around a frame: x0, y0, x1, y1. */
export function boxOf(q: Pt[]): [number, number, number, number] {
  const xs = q.map((p) => p[0]);
  const ys = q.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

type PartOf = (id: string) => LayoutPart | undefined;

/** Shift positions together so that their frames lie on the canvas (a group that is larger than the canvas starts
 *  at its edge). Rounded towards the inside: the server never finds a frame half a pixel outside. */
export function keptInside(rows: LayoutPosition[], partOf: PartOf, canvas: Pt): LayoutPosition[] {
  const all = rows.flatMap((p) => frameOf(p, partOf(p.part)) ?? []);
  if (all.length === 0) return rows;
  const [x0, y0, x1, y1] = boxOf(all);
  const shift = (lo: number, hi: number, max: number) =>
    lo < 0 ? Math.ceil(-lo) : hi > max ? Math.max(Math.floor(max - hi), Math.ceil(-lo)) : 0;
  const dx = shift(x0, x1, canvas[0]);
  const dy = shift(y0, y1, canvas[1]);
  return dx || dy ? rows.map((p) => ({ ...p, x: p.x + dx, y: p.y + dy })) : rows;
}

/** Move a position to ``x`` / ``y``, its frame kept on the canvas. */
export const movedTo = (p: LayoutPosition, x: number, y: number, part: LayoutPart | undefined, canvas: Pt) =>
  keptInside([{ ...p, x: Math.round(x), y: Math.round(y) }], () => part, canvas)[0]!;

export type Arrangement = InspectionLayout["arrangement"];

/** How several positions are placed. ``gap``: px from one frame to the next (left edge to left edge, top to top);
 *  null = automatic: the frames touch, or overlap evenly where the canvas is too small for them. */
export interface Placing {
  arrangement: Arrangement;
  columns: number; // grid only
  gap: [number | null, number | null];
}

export const columnsOf = (how: Pick<Placing, "arrangement" | "columns">, n: number) =>
  how.arrangement === "vertical" ? 1 : Math.max(1, how.arrangement === "horizontal" ? n : Math.min(how.columns, n));

const step = (size: number, canvas: number, n: number, gap: number | null) =>
  gap ?? (n < 2 ? 0 : Math.min(Math.ceil(size), Math.max(0, Math.floor((canvas - size) / (n - 1)))));

/** The positions in a column, a row or a grid (in their order: left to right, then the next line). It starts at
 *  ``origin``, or at the top left corner of where they are now. */
export function arranged(
  rows: LayoutPosition[],
  partOf: PartOf,
  canvas: Pt,
  how: Placing,
  origin?: Pt,
): LayoutPosition[] {
  const boxes = rows.map((p) => {
    const q = frameOf(p, partOf(p.part));
    return q && boxOf(q);
  });
  const known = boxes.filter((b) => b != null);
  if (known.length === 0) return rows;
  const cols = columnsOf(how, rows.length);
  const dx = step(Math.max(...known.map((b) => b[2] - b[0])), canvas[0], cols, how.gap[0]);
  const dy = step(Math.max(...known.map((b) => b[3] - b[1])), canvas[1], Math.ceil(rows.length / cols), how.gap[1]);
  const [x0, y0] = origin ?? [Math.min(...known.map((b) => b[0])), Math.min(...known.map((b) => b[1]))];
  const out = rows.map((p, i) => {
    const b = boxes[i];
    if (!b) return p;
    const x = p.x + x0 + (i % cols) * dx - b[0];
    const y = p.y + y0 + Math.floor(i / cols) * dy - b[1];
    return { ...p, x: Math.round(x), y: Math.round(y) };
  });
  return keptInside(out, partOf, canvas);
}

/** ``n`` more positions with the same part. They start where the part file has the part, or behind the last
 *  position that already holds it: below it, to its right (a row), or on the next line (a grid). */
export function addPositions(
  layout: Pick<InspectionLayout, "positions">,
  part: LayoutPart,
  n: number,
  canvasOf: (cameraSet: string) => Pt,
  how: Placing,
): LayoutPosition[] {
  const last = layout.positions.filter((p) => p.part === part.recipe_id).at(-1);
  const one: LayoutPosition = {
    part: part.recipe_id,
    camera_set: last?.camera_set ?? part.camera_set,
    x: Math.round(part.corners[0]![0]!),
    y: Math.round(part.corners[0]![1]!),
    rotation: last?.rotation ?? part.rotation,
    label: null,
    enabled: true,
    empty: last?.empty ?? "ng",
  };
  let origin: Pt | undefined;
  if (last) {
    const same = layout.positions.filter((p) => p.part === last.part && p.camera_set === last.camera_set);
    const left = Math.min(...same.map((p) => boxOf(frameOf(p, part)!)[0]));
    const [x0, y0, x1, y1] = boxOf(frameOf(last, part)!);
    origin =
      how.arrangement === "horizontal"
        ? [x0 + (how.gap[0] ?? Math.ceil(x1 - x0)), y0]
        : [how.arrangement === "grid" ? left : x0, y0 + (how.gap[1] ?? Math.ceil(y1 - y0))];
  }
  return arranged(Array.from({ length: n }, () => ({ ...one })), () => part, canvasOf(one.camera_set), how, origin);
}
