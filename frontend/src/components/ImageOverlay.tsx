// SVG layer that scales exactly like an <img style="width:100%;height:100%;object-fit:contain">
// of the given natural size: draw in image pixel coordinates.
import type { ReactNode } from "react";

interface Props {
  width: number;
  height: number;
  children: ReactNode;
}

export function ImageOverlay({ width, height, children }: Props) {
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}
    >
      {children}
    </svg>
  );
}

/** Detected corners as normalized (0..1) points on a frame of width x height. */
export function PointsOverlay({
  width,
  height,
  points,
  color = "#40c057",
}: {
  width: number;
  height: number;
  points: [number, number][];
  color?: string;
}) {
  const r = Math.max(width, height) / 300;
  return (
    <ImageOverlay width={width} height={height}>
      {points.map(([x, y], i) => (
        <circle key={i} cx={x * width} cy={y * height} r={r} fill={color} stroke="black" strokeWidth={r / 4} />
      ))}
    </ImageOverlay>
  );
}

/** Closed polygons in image px, e.g. camera footprints on the canvas. */
export function PolygonsOverlay({
  width,
  height,
  polygons,
}: {
  width: number;
  height: number;
  polygons: { key: string; points: [number, number][]; color: string }[];
}) {
  const sw = Math.max(width, height) / 400;
  return (
    <ImageOverlay width={width} height={height}>
      {polygons.map((p) => (
        <g key={p.key}>
          <polygon
            points={p.points.map(([x, y]) => `${x},${y}`).join(" ")}
            fill="none"
            stroke={p.color}
            strokeWidth={sw}
            strokeDasharray={`${sw * 4} ${sw * 3}`}
          />
          {p.points[0] && (
            <text x={p.points[0][0] + sw * 4} y={p.points[0][1] + sw * 16} fill={p.color} fontSize={sw * 14}>
              {p.key}
            </text>
          )}
        </g>
      ))}
    </ImageOverlay>
  );
}
