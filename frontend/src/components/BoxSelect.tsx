// Draw one box over an <img style="object-fit:contain"> of the given natural size (e.g. the live view).
// The box is given and returned as parts of the picture (0..1): x, y, width, height.
import { useRef, useState } from "react";

export type Box = [number, number, number, number];

interface Props {
  width: number;
  height: number;
  box: Box | null;
  /** Drawing is possible (otherwise the box is only shown). */
  active: boolean;
  onChange: (box: Box) => void;
  color?: string;
}

export function BoxSelect({ width, height, box, active, onChange, color = "#ffd43b" }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<[number, number, number, number] | null>(null);
  const at = (e: React.PointerEvent): [number, number] => {
    const el = svg.current;
    const m = el?.getScreenCTM();
    if (!el || !m) return [0, 0];
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [Math.min(width, Math.max(0, p.x)), Math.min(height, Math.max(0, p.y))];
  };
  const shown: [number, number, number, number] | null = drag
    ? [Math.min(drag[0], drag[2]), Math.min(drag[1], drag[3]), Math.abs(drag[2] - drag[0]), Math.abs(drag[3] - drag[1])]
    : box
      ? [box[0] * width, box[1] * height, box[2] * width, box[3] * height]
      : null;
  const sw = Math.max(width, height) / 350;
  return (
    <svg
      ref={svg}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      style={{
        position: "absolute",
        inset: 0,
        width: "100%",
        height: "100%",
        pointerEvents: active ? "all" : "none",
        cursor: active ? "crosshair" : undefined,
        touchAction: "none",
      }}
      onPointerDown={(e) => {
        if (!active) return;
        const [x, y] = at(e);
        (e.target as Element).setPointerCapture?.(e.pointerId);
        setDrag([x, y, x, y]);
      }}
      onPointerMove={(e) => {
        if (!drag) return;
        const [x, y] = at(e);
        setDrag([drag[0], drag[1], x, y]);
      }}
      onPointerUp={() => {
        if (!drag) return;
        const [x0, y0, x1, y1] = drag;
        setDrag(null);
        const w = Math.abs(x1 - x0);
        const h = Math.abs(y1 - y0);
        if (w < width / 200 || h < height / 200) return; // a click, not a box
        onChange([Math.min(x0, x1) / width, Math.min(y0, y1) / height, w / width, h / height]);
      }}
    >
      {shown && (
        <rect
          x={shown[0]}
          y={shown[1]}
          width={shown[2]}
          height={shown[3]}
          fill={`${color}22`}
          stroke={color}
          strokeWidth={sw}
          strokeDasharray={drag ? `${sw * 4} ${sw * 3}` : undefined}
        />
      )}
    </svg>
  );
}
