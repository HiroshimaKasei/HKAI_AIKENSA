// Operator screens that fit the window (1920 x 1080 station window: no page scrollbar). On a wide and tall enough
// window the page is exactly the space under the header, one child takes the free height (flex: 1) and pictures
// are sized to it; on smaller windows the page flows normally and scrolls.
import { Stack, type MantineSpacing } from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { type CSSProperties, type ReactNode, useLayoutEffect, useRef, useState } from "react";
import classes from "./FitScreen.module.css";

/** The height under the app header (AppShell padding above and below). */
export const SCREEN_H = "calc(100dvh - var(--app-shell-header-offset, 0px) - 2 * var(--app-shell-padding, 0px))";

/** True when the page should fit the window (at least ``minWidth`` wide and a usable height); else it flows and
 * scrolls. */
export function useFitScreen(minWidth = "62em"): boolean {
  return !!useMediaQuery(`(min-width: ${minWidth}) and (min-height: 700px)`, undefined, {
    getInitialValueInEffect: false,
  });
}

/** A column exactly as high as the space under the header (when ``fit``); give one child ``flex: 1``. */
export function FitScreen({
  fit,
  minHeight = 620,
  gap = "sm",
  children,
}: {
  fit: boolean;
  minHeight?: number;
  gap?: MantineSpacing;
  children: ReactNode;
}) {
  return (
    <Stack gap={gap} h={fit ? SCREEN_H : undefined} mih={fit ? minHeight : undefined} className={fit ? classes.fit : undefined}>
      {children}
    </Stack>
  );
}

/** The free space of a flex column: ``flex: 1``, may shrink to ``minHeight``. */
export const fillStyle = (minHeight = 0): CSSProperties => ({
  flex: 1,
  minHeight,
  display: "flex",
  flexDirection: "column",
});

/** The largest box of the given shape (width / height) that fits the free space, centred (``fit``); otherwise
 * the full width at that shape. Children are laid over the box (position: absolute fits it exactly), so overlays
 * in image pixels line up with the picture. */
export function AspectFit({
  aspect,
  fit,
  minHeight = 80,
  style,
  children,
}: {
  aspect: number;
  fit: boolean;
  minHeight?: number;
  style?: CSSProperties;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [space, setSpace] = useState<[number, number] | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!fit || !el) return;
    const ro = new ResizeObserver(([e]) => {
      if (e) setSpace([e.contentRect.width, e.contentRect.height]);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [fit]);
  if (!fit) {
    return (
      <div style={style}>
        <div style={{ position: "relative", width: "100%", aspectRatio: String(aspect) }}>{children}</div>
      </div>
    );
  }
  const w = space ? Math.max(0, Math.min(space[0], space[1] * aspect)) : 0;
  return (
    <div
      ref={ref}
      style={{
        flex: 1,
        minHeight,
        minWidth: 0,
        display: "flex",
        alignItems: "flex-start",
        justifyContent: "center",
        ...style,
      }}
    >
      {space && <div style={{ position: "relative", width: w, height: w / aspect, flex: "none" }}>{children}</div>}
    </div>
  );
}
