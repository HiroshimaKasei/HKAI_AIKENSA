// Interactive rectangle on a part image: drag inside to move, drag a corner to resize, drag on empty space to
// draw a new one. Coordinates are part-image pixels (the image may be served scaled; it is stretched back).
import { Box } from "@mantine/core";
import { type PointerEvent as ReactPointerEvent, useRef, useState } from "react";
import type { Rect4 } from "@/api/client";

type Mode = {
  kind: "move" | "nw" | "ne" | "sw" | "se" | "draw";
  start: [number, number];
  rect: Rect4;
  view: Rect4; // the view is frozen while dragging (zoom follows the rectangle only between drags)
} | null;

interface Props {
  imageUrl: string | null;
  size: [number, number]; // part image width, height
  rect: Rect4;
  onChange: (r: Rect4) => void;
  lockSize?: boolean;
  zoom?: boolean; // show the area around the rectangle instead of the whole part
  ghosts?: { rect: Rect4; label: string }[]; // reference rectangles (e.g. the part file value)
  height?: number;
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export function normalizeRect(r: Rect4, size: [number, number]): Rect4 {
  const w = clamp(Math.round(r[2]), 1, size[0]);
  const h = clamp(Math.round(r[3]), 1, size[1]);
  return [clamp(Math.round(r[0]), 0, size[0] - w), clamp(Math.round(r[1]), 0, size[1] - h), w, h];
}

export function RoiEditor({ imageUrl, size, rect, onChange, lockSize, zoom, ghosts = [], height = 520 }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const [mode, setMode] = useState<Mode>(null);
  const [W, H] = size;

  // view: whole part, or the rectangle with a margin (keeps the rectangle large on a 6000 px wide strip)
  let view: Rect4 = [0, 0, W, H];
  if (mode) {
    view = mode.view;
  } else if (zoom) {
    const m = Math.max(rect[2], rect[3]) * 0.75 + 40;
    const x0 = clamp(rect[0] - m, 0, W);
    const y0 = clamp(rect[1] - m, 0, H);
    view = [x0, y0, clamp(rect[0] + rect[2] + m, 0, W) - x0, clamp(rect[1] + rect[3] + m, 0, H) - y0];
  }
  const unit = Math.max(view[2], view[3]) / 100; // handle / stroke size in image px

  const toImage = (e: ReactPointerEvent): [number, number] => {
    const el = svg.current;
    const ctm = el?.getScreenCTM();
    if (!el || !ctm) return [0, 0];
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(ctm.inverse());
    return [p.x, p.y];
  };

  const begin = (kind: NonNullable<Mode>["kind"]) => (e: ReactPointerEvent) => {
    e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    const pt = toImage(e);
    if (kind === "draw" && lockSize) {
      // size locked: a click moves the rectangle's centre there
      onChange(normalizeRect([pt[0] - rect[2] / 2, pt[1] - rect[3] / 2, rect[2], rect[3]], size));
      const moved = normalizeRect([pt[0] - rect[2] / 2, pt[1] - rect[3] / 2, rect[2], rect[3]], size);
      setMode({ kind: "move", start: pt, rect: moved, view });
      return;
    }
    setMode({ kind: lockSize && kind !== "move" ? "move" : kind, start: pt, rect, view });
  };

  const move = (e: ReactPointerEvent) => {
    if (!mode) return;
    const [x, y] = toImage(e);
    const dx = x - mode.start[0];
    const dy = y - mode.start[1];
    const [rx, ry, rw, rh] = mode.rect;
    let r: Rect4;
    switch (mode.kind) {
      case "move":
        r = [rx + dx, ry + dy, rw, rh];
        break;
      case "nw":
        r = [rx + dx, ry + dy, rw - dx, rh - dy];
        break;
      case "ne":
        r = [rx, ry + dy, rw + dx, rh - dy];
        break;
      case "sw":
        r = [rx + dx, ry, rw - dx, rh + dy];
        break;
      case "se":
        r = [rx, ry, rw + dx, rh + dy];
        break;
      default: {
        const [sx, sy] = mode.start;
        r = [Math.min(sx, x), Math.min(sy, y), Math.abs(x - sx), Math.abs(y - sy)];
      }
    }
    if (r[2] < 0 || r[3] < 0) return;
    onChange(normalizeRect(r, size));
  };

  const [x, y, w, h] = rect;
  const handles: [NonNullable<Mode>["kind"], number, number][] = [
    ["nw", x, y],
    ["ne", x + w, y],
    ["sw", x, y + h],
    ["se", x + w, y + h],
  ];
  return (
    <Box style={{ border: "1px solid var(--mantine-color-default-border)", borderRadius: 6, overflow: "hidden" }}>
      <svg
        ref={svg}
        viewBox={view.join(" ")}
        preserveAspectRatio="xMidYMid meet"
        style={{ width: "100%", height, display: "block", background: "#202225", touchAction: "none", cursor: "crosshair" }}
        onPointerDown={begin("draw")}
        onPointerMove={move}
        onPointerUp={() => setMode(null)}
        onPointerCancel={() => setMode(null)}
      >
        {imageUrl ? (
          <image href={imageUrl} x={0} y={0} width={W} height={H} preserveAspectRatio="none" />
        ) : (
          <rect x={0} y={0} width={W} height={H} fill="#3a3d42" />
        )}
        {ghosts.map((g) => (
          <g key={g.label}>
            <rect
              x={g.rect[0]}
              y={g.rect[1]}
              width={g.rect[2]}
              height={g.rect[3]}
              fill="none"
              stroke="#adb5bd"
              strokeWidth={unit * 0.35}
              strokeDasharray={`${unit} ${unit}`}
            />
            <text x={g.rect[0]} y={g.rect[1] - unit * 0.6} fill="#ced4da" fontSize={unit * 2.2}>
              {g.label}
            </text>
          </g>
        ))}
        <rect
          x={x}
          y={y}
          width={w}
          height={h}
          fill="rgba(34,139,230,0.18)"
          stroke="#339af0"
          strokeWidth={unit * 0.5}
          style={{ cursor: "move" }}
          onPointerDown={begin("move")}
        />
        <text x={x} y={y + h + unit * 2.6} fill="#74c0fc" fontSize={unit * 2.4} fontFamily="monospace">
          {`${w} × ${h}`}
        </text>
        {!lockSize &&
          handles.map(([k, hx, hy]) => (
            <rect
              key={k}
              x={hx - unit}
              y={hy - unit}
              width={unit * 2}
              height={unit * 2}
              fill="#fff"
              stroke="#339af0"
              strokeWidth={unit * 0.3}
              style={{ cursor: k === "nw" || k === "se" ? "nwse-resize" : "nesw-resize" }}
              onPointerDown={begin(k)}
            />
          ))}
      </svg>
    </Box>
  );
}
