// Live merged canvas over /ws/merge/{profile}/preview (binary JPEG; text {"error": ...} on problems).
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Box, Center, Loader } from "@mantine/core";
import { wsUrl } from "@/api/client";
import { CalibrationNotReady, type CalibTab } from "@/components/CalibrationNotReady";

interface Props {
  profile: string;
  /** Recipe id: show the canvas with that part's own adjustment applied. */
  part?: string | null;
  fps?: number;
  height?: number | string;
  overlay?: ReactNode;
  /** Shown instead of the canvas while the server reports a problem (e.g. no calibration yet). The preview keeps
   * reconnecting, so the canvas comes back on its own once the problem is fixed. */
  fallback?: (error: string) => ReactNode;
  /** Without a fallback: the "not ready" panel's button opens this calibration step. */
  onGo?: (tab: CalibTab) => void;
}

export function MergePreview({ profile, part, fps = 4, height = 420, overlay, fallback, onGo }: Props) {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const urlRef = useRef<string | null>(null);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let disposed = false;
    const connect = () => {
      const q = `fps=${fps}${part ? `&part=${encodeURIComponent(part)}` : ""}`;
      ws = new WebSocket(wsUrl(`/ws/merge/${encodeURIComponent(profile)}/preview?${q}`));
      ws.binaryType = "blob";
      ws.onmessage = (msg) => {
        if (typeof msg.data === "string") {
          try {
            setError((JSON.parse(msg.data) as { error?: string }).error ?? null);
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
        if (!disposed) timer = window.setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      ws?.close();
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
      setSrc(null);
    };
  }, [profile, part, fps]);

  if (error && fallback) return <>{fallback(error)}</>;
  if (error) return <CalibrationNotReady profile={profile} message={error} onGo={onGo} height={height} />;
  return (
    <Box h={height} bg="dark.8" style={{ borderRadius: 8, overflow: "hidden", position: "relative" }}>
      {src && <img src={src} alt={profile} style={{ width: "100%", height: "100%", objectFit: "contain" }} />}
      {src && !error && overlay}
      {!src && !error && (
        <Center h="100%">
          <Loader color="gray" size="sm" />
        </Center>
      )}
    </Box>
  );
}
