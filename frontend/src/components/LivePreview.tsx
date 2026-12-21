// Live camera view: binary JPEG frames over /ws/cameras/{id}/preview, shown via object URLs.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Badge, Box, Center, Loader, Text } from "@mantine/core";
import { useTranslation } from "react-i18next";
import { wsUrl } from "@/api/client";
import { useStatus } from "@/hooks/useStatus";

interface Props {
  cameraId: string;
  fps?: number;
  maxWidth?: number;
  height?: number | string;
  /** Drawn on top of the image; use an <ImageOverlay> so it scales exactly like the frame. A function gets the
   *  size of the frames shown (px). */
  overlay?: ReactNode | ((width: number, height: number) => ReactNode);
  /** Show the camera's capture fps and the preview's display fps in a corner (default true). */
  showFps?: boolean;
}

export function LivePreview({
  cameraId,
  fps = 10,
  maxWidth = 1280,
  height = 360,
  overlay,
  showFps = true,
}: Props) {
  const { t } = useTranslation();
  const [src, setSrc] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const urlRef = useRef<string | null>(null);
  const shown = useRef<number[]>([]);
  const [displayFps, setDisplayFps] = useState(0);
  const [size, setSize] = useState<[number, number] | null>(null);
  const { data: status } = useStatus();
  const cam = status?.cameras.find((c) => c.camera_id === cameraId);

  useEffect(() => {
    const id = window.setInterval(() => {
      const now = performance.now();
      shown.current = shown.current.filter((ts) => now - ts < 3000);
      setDisplayFps(shown.current.length / 3);
    }, 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let disposed = false;
    let attempt = 0;

    const connect = () => {
      ws = new WebSocket(
        wsUrl(`/ws/cameras/${encodeURIComponent(cameraId)}/preview?fps=${fps}&max_width=${maxWidth}`),
      );
      ws.binaryType = "blob";
      ws.onopen = () => {
        attempt = 0;
        setConnected(true);
      };
      ws.onmessage = (msg) => {
        const url = URL.createObjectURL(msg.data as Blob);
        if (urlRef.current) URL.revokeObjectURL(urlRef.current);
        urlRef.current = url;
        shown.current.push(performance.now());
        setSrc(url);
      };
      ws.onclose = () => {
        setConnected(false);
        if (disposed) return;
        timer = window.setTimeout(connect, Math.min(500 * 2 ** attempt++, 5000));
      };
    };
    connect();

    return () => {
      disposed = true;
      window.clearTimeout(timer);
      ws?.close();
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    };
  }, [cameraId, fps, maxWidth]);

  return (
    <Box
      h={height}
      bg="dark.8"
      style={{ borderRadius: 8, overflow: "hidden", position: "relative", display: "flex", justifyContent: "center" }}
    >
      {src ? (
        <img
          src={src}
          alt={cameraId}
          style={{ width: "100%", height: "100%", objectFit: "contain" }}
          onLoad={(e) => {
            const { naturalWidth: w, naturalHeight: h } = e.currentTarget;
            setSize((s) => (s && s[0] === w && s[1] === h ? s : [w, h]));
          }}
        />
      ) : (
        <Center w="100%">
          <Loader color="gray" size="sm" />
        </Center>
      )}
      {src && (typeof overlay === "function" ? size && overlay(size[0], size[1]) : overlay)}
      {showFps && cam && (
        <Badge pos="absolute" top={6} right={8} variant="filled" color="dark" tt="none" style={{ opacity: 0.85 }}>
          {t("camera.fpsBadge", { capture: cam.fps.toFixed(1), max: cam.max_fps, display: displayFps.toFixed(1) })}
        </Badge>
      )}
      {!connected && src && (
        <Text size="xs" c="yellow" pos="absolute" top={6} left={10}>
          {t("camera.reconnecting")}
        </Text>
      )}
    </Box>
  );
}
