// 検査 live view as the inspection sees it (legacy: the part band only, the 型部 crop in a small view):
// the part's crop of both cameras merged (/ws/production/live, merged straight onto the part image, so only that
// area is computed), the windows its steps look at drawn on it (型部 / katabu rectangle, end strips …), and each
// rectangle window live in a small view under it at its own resolution.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Box, Card, Center, Group, Loader, Text } from "@mantine/core";

import { api, wsUrl } from "@/api/client";

type Rect = [number, number, number, number];
const WIN_W = 420; // px on screen, small window views
const WIN_H = 150;
const COLORS = [
  "#fab005",
  "#40c057",
  "#e64980",
  "#7950f2",
  "#fd7e14",
  "#22b8cf",
];
const WIN_GAP = 8;

/** Width of a small window view on screen (its own shape, at most WIN_W x WIN_H, + card padding). */
const cardWidth = (aspect: number) => Math.min(WIN_W, WIN_H * aspect) + 10;

/** Left edge of each small view so it sits under its window on the picture: centred on the window's x, kept
 *  inside the row, never overlapping (pushed right, then back left if the row is too short). */
export function placeUnder(
  centres: number[],
  widths: number[],
  rowWidth: number,
  gap = WIN_GAP,
): number[] {
  const order = centres
    .map((_, i) => i)
    .sort((a, b) => centres[a]! - centres[b]!);
  const left = new Array<number>(centres.length).fill(0);
  let edge = 0;
  for (const i of order) {
    const want = Math.min(
      Math.max(centres[i]! - widths[i]! / 2, 0),
      Math.max(rowWidth - widths[i]!, 0),
    );
    left[i] = Math.max(want, edge);
    edge = left[i]! + widths[i]! + gap;
  }
  let limit = rowWidth;
  for (const i of [...order].reverse()) {
    left[i] = Math.max(Math.min(left[i]!, limit - widths[i]!), 0);
    limit = left[i]! - gap;
  }
  return left;
}

/** Live JPEG frames of one part (or one window of it); ``error`` while the server reports a problem. */
export function useLiveJpeg(
  part: string,
  window: string | null,
  maxWidth: number,
  fps: number,
  position?: number, // of the selected inspection layout: the part where the layout has it
) {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const urlRef = useRef<string | null>(null);
  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let disposed = false;
    const connect = () => {
      const q = new URLSearchParams({
        part,
        fps: String(fps),
        max_width: String(maxWidth),
      });
      if (window) q.set("window", window);
      if (position) q.set("position", String(position));
      ws = new WebSocket(wsUrl(`/ws/production/live?${q.toString()}`));
      ws.binaryType = "blob";
      ws.onmessage = (msg) => {
        if (typeof msg.data === "string") {
          try {
            setError(
              (JSON.parse(msg.data) as { error?: string }).error ?? msg.data,
            );
          } catch {
            setError(msg.data);
          }
          return;
        }
        setError(null);
        const url = URL.createObjectURL(msg.data as Blob);
        if (urlRef.current) URL.revokeObjectURL(urlRef.current);
        urlRef.current = url;
        setSrc(url);
      };
      ws.onclose = () => {
        if (!disposed) timer = globalThis.setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      disposed = true;
      globalThis.clearTimeout(timer);
      ws?.close();
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
      setSrc(null);
      setError(null);
    };
  }, [part, window, maxWidth, fps, position]);
  return { src, error };
}

interface Win {
  steps: string[];
  r: Rect;
  strip: boolean;
}

/** Windows of the part's enabled steps (part-image px); steps on the same window share one entry. */
function useWindows(part: string, size: [number, number] | null): Win[] {
  const reg = useQuery({
    queryKey: ["part-regions", part],
    queryFn: () => api.partRegions(part),
    staleTime: 30_000,
  });
  const groups = new Map<string, Win>();
  for (const w of reg.data?.windows ?? []) {
    if (!w.enabled) continue;
    let r: Rect | null = null;
    let strip = false;
    if (w.kind === "rect" && w.rect) r = w.rect as Rect;
    if (w.kind === "strip" && w.px && size) {
      const px = Math.min(w.px, size[0]);
      r =
        w.strip === "left"
          ? [0, 0, px, size[1]]
          : [size[0] - px, 0, px, size[1]];
      strip = true;
    }
    if (!r) continue;
    const k = r.join(",");
    const g = groups.get(k);
    if (g) g.steps.push(w.step);
    else groups.set(k, { steps: [w.step], r, strip });
  }
  return [...groups.values()];
}

export function PartLiveView({
  part,
  areas,
  maxHeight,
  fill = false,
  fallback,
}: {
  part: string;
  /** Draw the windows on the crop. */
  areas: boolean;
  maxHeight: string;
  /** Take the free height of a flex column (the picture fits it) instead of ``maxHeight``. */
  fill?: boolean;
  /** Shown while the merged part image is not possible (e.g. not calibrated yet); the stream keeps trying. */
  fallback: (error: string) => ReactNode;
}) {
  const { src, error } = useLiveJpeg(part, null, 1600, 6);
  const geo = useQuery({
    queryKey: ["part-geometry", part],
    queryFn: () => api.partGeometry(part),
    staleTime: 30_000,
  });
  const size =
    (geo.data?.part_image_size as [number, number] | null | undefined) ?? null;
  const wins = useWindows(part, size);
  const rects = wins.filter((w) => !w.strip);
  // where the picture is drawn (object-fit: contain), so each small view can sit under its window
  const imgRef = useRef<HTMLImageElement | null>(null);
  const [box, setBox] = useState<[number, number] | null>(null);
  useEffect(() => {
    const el = imgRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() =>
      setBox([el.clientWidth, el.clientHeight]),
    );
    ro.observe(el);
    return () => ro.disconnect();
  }, [src != null]); // eslint-disable-line react-hooks/exhaustive-deps
  let lefts: number[] | null = null;
  if (box && size && box[0] > 0 && box[1] > 0) {
    const [ew, eh] = box;
    const drawn = Math.min(ew, eh * (size[0] / size[1])); // picture width on screen
    const x0 = (ew - drawn) / 2;
    lefts = placeUnder(
      rects.map((w) => x0 + ((w.r[0] + w.r[2] / 2) / size[0]) * drawn),
      rects.map((w) => cardWidth(w.r[2] / w.r[3])),
      ew,
    );
  }

  if (error) return <>{fallback(error)}</>;
  return (
    <Box
      style={
        fill
          ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }
          : undefined
      }
    >
      <Box
        pos="relative"
        bg="dark.8"
        style={{
          borderRadius: 8,
          overflow: "hidden",
          minHeight: fill ? 80 : src ? undefined : 160,
          flex: fill ? 1 : undefined,
        }}
      >
        {src ? (
          <img
            ref={imgRef}
            src={src}
            alt={part}
            style={
              fill
                ? {
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    objectFit: "contain",
                  }
                : {
                    display: "block",
                    width: "100%",
                    maxHeight,
                    objectFit: "contain",
                  }
            }
          />
        ) : (
          <Center
            h={fill ? undefined : 160}
            pos={fill ? "absolute" : undefined}
            inset={fill ? 0 : undefined}
          >
            <Loader color="gray" size="sm" />
          </Center>
        )}
        {src && areas && size && <WindowFrames size={size} wins={wins} />}
      </Box>
      {rects.length > 0 && (
        // each view under its window (x of the window on the picture); left to right until the picture is measured
        <Group
          gap={0}
          mt="xs"
          align="flex-start"
          wrap="nowrap"
          style={{ flex: "none", overflowX: "auto" }}
        >
          {(lefts
            ? rects
                .map((w, i) => ({ w, i }))
                .sort((a, b) => lefts![a.i]! - lefts![b.i]!)
            : rects.map((w, i) => ({ w, i }))
          ).map(({ w, i }, k, arr) => {
            const prev = k > 0 ? arr[k - 1]! : null;
            const prevEnd =
              prev && lefts
                ? lefts[prev.i]! + cardWidth(prev.w.r[2] / prev.w.r[3])
                : 0;
            const ml = lefts ? lefts[i]! - prevEnd : k > 0 ? WIN_GAP : 0;
            return (
              <Box key={w.r.join(",")} style={{ marginLeft: ml, flex: "none" }}>
                <WindowLive
                  part={part}
                  step={w.steps[0]!}
                  label={w.steps.join(" · ")}
                  color={COLORS[wins.indexOf(w) % COLORS.length]!}
                  aspect={w.r[2] / w.r[3]}
                />
              </Box>
            );
          })}
        </Group>
      )}
    </Box>
  );
}

function WindowFrames({ size, wins }: { size: [number, number]; wins: Win[] }) {
  const [pw, ph] = size;
  const u = Math.max(pw, ph * 3) / 400; // stroke / text unit in part-image px
  return (
    <svg
      viewBox={`0 0 ${pw} ${ph}`}
      preserveAspectRatio="xMidYMid meet"
      style={{
        position: "absolute",
        inset: 0,
        width: "100%",
        height: "100%",
        pointerEvents: "none",
      }}
    >
      {wins.map((w, i) => {
        const [x, y, ww, hh] = w.r;
        const color = COLORS[i % COLORS.length];
        return (
          <g key={w.r.join(",")}>
            <rect
              x={x}
              y={y}
              width={ww}
              height={hh}
              fill="none"
              stroke={color}
              strokeWidth={u * 0.6}
              strokeDasharray={w.strip ? `${u * 2} ${u * 1.2}` : undefined}
            />
            {w.steps.map((s, j) => (
              <text
                key={s}
                x={x + u * 1.5}
                y={y + u * (7 + j * 7)}
                fill={color}
                fontSize={u * 6}
                fontWeight={700}
                stroke="#000"
                strokeWidth={u * 0.8}
                paintOrder="stroke"
              >
                {s}
              </text>
            ))}
          </g>
        );
      })}
    </svg>
  );
}

/** One window of the part, live at its own resolution (e.g. the 型部 detection area). */
function WindowLive({
  part,
  step,
  label,
  color,
  aspect,
}: {
  part: string;
  step: string;
  label: string;
  color: string;
  aspect: number;
}) {
  const { src, error } = useLiveJpeg(part, step, 640, 4);
  return (
    // small views (legacy: 256 x 128): at most WIN_H high, the window's own shape
    <Card
      withBorder
      padding={4}
      style={{ borderColor: color, width: cardWidth(aspect), flex: "none" }}
    >
      <Text size="xs" fw={700} c={color} px={4} truncate>
        {label}
      </Text>
      <Box
        bg="dark.8"
        style={{
          aspectRatio: String(aspect),
          borderRadius: 4,
          overflow: "hidden",
        }}
      >
        {src && !error ? (
          <img
            src={src}
            alt={step}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "contain",
              display: "block",
            }}
          />
        ) : (
          <Center h="100%">
            {error ? (
              <Text size="xs" c="dimmed" ta="center" px={4}>
                {error}
              </Text>
            ) : (
              <Loader color="gray" size="xs" />
            )}
          </Center>
        )}
      </Box>
    </Card>
  );
}
